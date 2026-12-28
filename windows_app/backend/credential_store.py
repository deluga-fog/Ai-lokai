"""Windows Credential Manager adapter for the Desktop Arena API key.

The key is stored per-user, never in the Desktop JSON config or event ledger.
Credential Manager protects it at rest; it does not isolate it from other code
running as the same Windows user or provide an OS sandbox.
"""
from __future__ import annotations

import ctypes
import os


# Stable Windows Credential Manager key: changing its spelling would strand saved keys.
TARGET_NAME = "Ai-lokai.Desktop.Arena.ApiKey"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
# CREDENTIALBLOB for a generic credential is limited to 5 * 512 bytes.
MAX_SECRET_BYTES = 5 * 512


class CredentialStoreError(RuntimeError):
    pass


class CredentialStoreUnavailable(CredentialStoreError):
    pass


class WindowsCredentialStore:
    """Store one opaque UTF-8 secret in the current user's Windows vault."""

    def __init__(self, *, platform_name: str | None = None):
        self._platform = os.name if platform_name is None else platform_name

    @property
    def available(self) -> bool:
        return self._platform == "nt"

    @staticmethod
    def _bindings():
        if os.name != "nt":
            raise CredentialStoreUnavailable("Windows Credential Manager доступен только в Desktop для Windows.")
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD),
                ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME),
                ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]

        advapi = ctypes.WinDLL("Advapi32", use_last_error=True)
        read = advapi.CredReadW
        read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                         ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
        read.restype = wintypes.BOOL
        write = advapi.CredWriteW
        write.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
        write.restype = wintypes.BOOL
        delete = advapi.CredDeleteW
        delete.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        delete.restype = wintypes.BOOL
        free = advapi.CredFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = None
        return wintypes, CREDENTIALW, read, write, delete, free

    def get(self) -> str | None:
        if not self.available:
            raise CredentialStoreUnavailable("Windows Credential Manager недоступен на этой платформе.")
        _wintypes, credential_type, read, _write, _delete, free = self._bindings()
        pointer = ctypes.POINTER(credential_type)()
        if not read(TARGET_NAME, CRED_TYPE_GENERIC, 0, ctypes.byref(pointer)):
            error = ctypes.get_last_error()
            if error == ERROR_NOT_FOUND:
                return None
            raise CredentialStoreError("Не удалось прочитать ключ из Windows Credential Manager.")
        try:
            entry = pointer.contents
            size = int(entry.CredentialBlobSize)
            if size <= 0 or size > MAX_SECRET_BYTES or not entry.CredentialBlob:
                raise CredentialStoreError("Запись ключа в Windows Credential Manager имеет недопустимый размер.")
            raw = ctypes.string_at(entry.CredentialBlob, size)
            try:
                value = raw.decode("utf-8", "strict")
            except UnicodeError as exc:
                raise CredentialStoreError("Запись ключа в Windows Credential Manager повреждена.") from exc
            if not value or any(ord(char) < 33 or ord(char) > 126 for char in value):
                raise CredentialStoreError("Запись ключа в Windows Credential Manager повреждена.")
            return value
        finally:
            free(pointer)

    def set(self, secret: str) -> None:
        if not self.available:
            raise CredentialStoreUnavailable("Безопасное сохранение ключа доступно только в Desktop для Windows.")
        if not isinstance(secret, str) or not secret or any(ord(char) < 33 or ord(char) > 126 for char in secret):
            raise ValueError("Ключ должен быть непустой печатной строкой без пробелов и переводов строки.")
        raw = secret.encode("utf-8")
        if len(raw) > MAX_SECRET_BYTES:
            raise ValueError("Ключ превышает допустимый размер.")
        _wintypes, credential_type, _read, write, _delete, _free = self._bindings()
        blob = ctypes.create_string_buffer(raw, len(raw))
        record = credential_type()
        record.Type = CRED_TYPE_GENERIC
        record.TargetName = TARGET_NAME
        record.CredentialBlobSize = len(raw)
        record.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
        record.Persist = CRED_PERSIST_LOCAL_MACHINE
        record.UserName = "AI-lokai Desktop"
        if not write(ctypes.byref(record), 0):
            raise CredentialStoreError("Не удалось сохранить ключ в Windows Credential Manager.")

    def delete(self) -> None:
        if not self.available:
            raise CredentialStoreUnavailable("Удаление ключа из хранилища доступно только в Desktop для Windows.")
        _wintypes, _credential_type, _read, _write, delete, _free = self._bindings()
        if not delete(TARGET_NAME, CRED_TYPE_GENERIC, 0):
            error = ctypes.get_last_error()
            if error != ERROR_NOT_FOUND:
                raise CredentialStoreError("Не удалось удалить ключ из Windows Credential Manager.")
