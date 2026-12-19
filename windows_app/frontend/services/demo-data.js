// All content here is synthetic and never connected to a model or user files.
export const demoMessages = [
  {
    role: "user",
    text: "Помоги разобраться в структуре проекта и предложи безопасный план изменений.",
  },
  {
    role: "assistant",
    thinking:
      "Демонстрационный блок: провайдер и реальные рассуждения не подключены.",
    text: 'Я изучил демонстрационный проект. Начнём с проверки структуры, затем добавим тесты и только после этого внесём изменения.\n\nПример функции:\n```python\ndef summarize_files(paths):\n    return {"total": len(paths), "names": [path.name for path in paths]}\n```\n\nВсе показанные действия и файлы — примеры интерфейса, а не реальные операции.',
    activity: [
      {
        title: "Изучение проекта",
        items: ["Прочитан demo/agent.py", "Проверена структура каталогов"],
        time: "4,2 с",
      },
      {
        title: "Изменение файлов",
        items: ["demo/service.py · +12 −3", "demo/test_service.py · +18 −0"],
        time: "8,7 с",
      },
      {
        title: "Выполнение команд",
        items: ["Проверка синтаксиса · пример", "Запуск тестов · пример"],
        time: "12,4 с",
      },
    ],
  },
];
export const demoFiles = [
  {
    name: "demo/agent.py",
    type: "Python",
    text: '# Демонстрационный файл\ndef run():\n    return "Пример, не реальный файл"\n',
  },
  {
    name: "demo/service.py",
    type: "Python",
    text: "# Демонстрационный файл\ndef summarize(items):\n    return len(items)\n",
  },
  {
    name: "demo/README.md",
    type: "Markdown",
    text: "# Демонстрационный проект\n\nЭти файлы не читаются с диска.",
  },
];
export const demoModels = [
  {
    name: "Пример модели 4B · Q4",
    size: "2,5 ГБ",
    context: "8 192",
    status: "Не загружена",
  },
  {
    name: "Пример модели 27B · Q5",
    size: "18,2 ГБ",
    context: "16 384",
    status: "Не загружена",
  },
];
