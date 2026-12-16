const CSRF = document.querySelector('meta[name="csrf-token"]').content;
let state = null, busy = false, submitting = false, translationBusy = false, translationStatusMessage = '', modelReady = false, readinessProbe = false, pending = null, permissionId = null, selectedImages = [], selectedAttachments = [], uploadedFileObjects = new Map(), uploadingFiles = false, logsLoaded = false;
let voiceCapabilities = null, voiceStatusProbe = false, voiceLastProbeAt = 0, voiceRequestBusy = false, voiceRecording = false, voiceStopping = false, voiceAutoSpeakAfterTurn = false;
let voiceRecorder = null, voiceStream = null, voiceChunks = [], voiceMaxTimer = null, lastVoiceObjectUrl = '';
let voiceAutoSpeakBaselineCount = 0, voiceAutoSpeakSessionId = '';
let permissionDeadlineTimer = null;
const sentImagePreviews = new Map(), queuedImagePreviews = [];
const $ = id => document.getElementById(id);
function esc(s){return String(s??"").replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
const historyMedia=window.matchMedia('(max-width:700px)');
let desktopHistoryHidden=false,mobileHistoryOpen=false;
try{desktopHistoryHidden=localStorage.getItem('aiWebHistoryHidden')==='1'}catch{}
function applyHistoryVisibility(){
  const mobile=historyMedia.matches,app=$('app'),button=$('toggleHistory');
  app.classList.toggle('history-hidden',!mobile&&desktopHistoryHidden);
  app.classList.toggle('history-open',mobile&&mobileHistoryOpen);
  const visible=mobile?mobileHistoryOpen:!desktopHistoryHidden;
  button.textContent=visible?(mobile?'Скрыть':'‹ Скрыть историю'):'☰ История';
  button.title=visible?'Скрыть историю чатов':'Показать историю чатов';
  button.setAttribute('aria-expanded',String(visible));
}
$('toggleHistory').onclick=()=>{
  if(historyMedia.matches)mobileHistoryOpen=!mobileHistoryOpen;
  else{desktopHistoryHidden=!desktopHistoryHidden;try{localStorage.setItem('aiWebHistoryHidden',desktopHistoryHidden?'1':'0')}catch{}}
  applyHistoryVisibility();
};
$('historyBackdrop').onclick=()=>{mobileHistoryOpen=false;applyHistoryVisibility()};
if(historyMedia.addEventListener)historyMedia.addEventListener('change',()=>{mobileHistoryOpen=false;applyHistoryVisibility()});
else if(historyMedia.addListener)historyMedia.addListener(()=>{mobileHistoryOpen=false;applyHistoryVisibility()});
applyHistoryVisibility();
function note(text){const n=$('notice');n.textContent=text;n.classList.add('show');setTimeout(()=>n.classList.remove('show'),3200)}
const DEFAULT_FILE_HINT='Перетащи файлы сюда или нажми ＋: копии сохранятся в папке чата; список покажет реальные имена и полные пути. Все типы файлов можно передать агенту по путям, фото — также байтами (до 10, 12 МБ каждое/40 МБ суммарно).';
const MAX_UPLOAD_FILES=20,MAX_UPLOAD_FILE_BYTES=25*1024*1024,MAX_UPLOAD_BATCH_BYTES=100*1024*1024;
const MAX_CHAT_IMAGES=10,MAX_CHAT_IMAGE_BYTES=12*1024*1024,MAX_CHAT_IMAGES_TOTAL_BYTES=40*1024*1024;
function updateFileHint(){
  if(uploadingFiles){$('fileHint').textContent='Сохраняю файлы в рабочую папку текущего чата…';return}
  if(selectedAttachments.length){
    const visionText=state?.allow_images===false?'В режиме Animagine изображения пойдут только как файлы по путям.':selectedImages.length?`Фото для vision: ${selectedImages.length}.`:'Фото как изображения не выбраны.';
    $('fileHint').textContent=`В очереди ${selectedAttachments.length} файл(ов); агенту будут переданы фактические имена и полные пути. ${visionText} Добавь вопрос и нажми «Отправить».`;return
  }
  if(state?.allow_images===false){$('fileHint').textContent='Файлы сохраняются в рабочую папку; добавь их в очередь, чтобы передать агенту пути. В режиме Animagine фото байтами не отправляются.';return}
  $('fileHint').textContent=DEFAULT_FILE_HINT
}
function renderSavedFiles(){
  const area=$('savedFilesArea'),list=$('savedFilesList'),count=$('savedFilesCount');
  if(!area||!list)return;
  const records=Array.isArray(state?.uploaded_files)?state.uploaded_files:[];
  area.hidden=records.length===0;
  if(count)count.textContent=`${records.length} сохранено · ${selectedAttachments.length} в очереди`;
  list.replaceChildren();
  records.forEach(record=>{
    if(!record||typeof record!=='object')return;
    const name=String(record.name||record.actual_name||record.stored_name||record.relative_path||'файл');
    const fullPath=String(record.full_path||record.path||'');
    const queued=!!fullPath&&selectedAttachments.some(item=>item.full_path===fullPath);
    const row=document.createElement('div');row.className='savedFileRow';
    const info=document.createElement('div');info.className='savedFileInfo';
    const fileName=document.createElement('span');fileName.className='savedFileName';fileName.textContent=name;
    const path=document.createElement('code');path.className='savedFilePath';path.textContent=fullPath||'Полный путь не указан';
    info.append(fileName,path);
    const actions=document.createElement('div');actions.className='savedFileActions';
    const status=document.createElement('span');status.className='savedFileStatus';status.textContent=queued?'В очереди':'Сохранён';
    const button=document.createElement('button');button.type='button';button.className='queueFileBtn'+(queued?' queued':'');button.textContent=queued?'Убрать из очереди':'Добавить в очередь';button.disabled=submitting||busy||translationBusy||uploadingFiles||!fullPath;
    button.onclick=()=>toggleSavedFile(record);
    actions.append(status,button);row.append(info,actions);list.append(row)
  })
}
function renderSelectedImages(){
  const area=$('imagePreviewArea'),list=$('imagePreviewList'),name=$('imagePreviewName');
  list.replaceChildren();
  selectedImages.forEach(item=>{
    if(!item.url)return;
    const wrap=document.createElement('div');wrap.className='imagePreviewThumbWrap';
    const image=document.createElement('img');image.src=item.url;image.alt='Предпросмотр: '+item.name;image.draggable=false;
    const remove=document.createElement('button');remove.type='button';remove.className='removeImageBtn';remove.textContent='×';remove.title='Убрать '+item.name+' из сообщения';remove.setAttribute('aria-label','Убрать '+item.name+' из очереди сообщения');remove.disabled=submitting||busy||translationBusy;
    remove.onclick=()=>removeQueuedAttachment(item.full_path);
    wrap.append(image,remove);list.append(wrap)
  });
  area.hidden=selectedImages.length===0;
  name.textContent=selectedImages.length?selectedImages.map(item=>item.name).join(', '):''
}
function removeQueuedAttachment(fullPath){
  const index=selectedAttachments.findIndex(item=>item.full_path===fullPath);
  if(index<0)return;
  const [removed]=selectedAttachments.splice(index,1);
  const imageIndex=selectedImages.indexOf(removed);
  if(imageIndex>=0)selectedImages.splice(imageIndex,1);
  if(removed.url)URL.revokeObjectURL(removed.url);
  renderSelectedImages();renderSavedFiles();updateFileHint();syncComposer()
}
function toggleSavedFile(record){
  const fullPath=String(record?.full_path||record?.path||'');if(!fullPath)return;
  if(selectedAttachments.some(item=>item.full_path===fullPath)){removeQueuedAttachment(fullPath);return}
  const name=String(record.name||record.actual_name||record.stored_name||record.relative_path||'файл');
  const file=uploadedFileObjects.get(fullPath)||null;
  const item={name,full_path:fullPath,size:Number(record.size)||Number(file?.size)||0,mime_type:String(record.mime_type||''),file,url:''};
  selectedAttachments.push(item);
  if(file&&item.mime_type&&state?.allow_images!==false){
    const selectedBytes=selectedImages.reduce((sum,current)=>sum+(Number(current.file?.size)||0),0);
    if(file.size<=MAX_CHAT_IMAGE_BYTES&&selectedImages.length<MAX_CHAT_IMAGES&&selectedBytes+file.size<=MAX_CHAT_IMAGES_TOTAL_BYTES){
      try{item.url=URL.createObjectURL(file);selectedImages.push(item)}catch{}
    }
  }
  renderSavedFiles();renderSelectedImages();updateFileHint();syncComposer()
}
function clearAttachmentQueue({keepUrls=false,updateHint=true}={}){
  if(!keepUrls)for(const item of selectedImages)if(item.url)URL.revokeObjectURL(item.url);
  selectedImages=[];selectedAttachments=[];uploadedFileObjects.clear();$('imageFile').value='';renderSelectedImages();renderSavedFiles();if(updateHint)updateFileHint()
}
function imagePreviewCache(sessionId){const key=String(sessionId||'');let cache=sentImagePreviews.get(key);if(!cache){cache=new Map();sentImagePreviews.set(key,cache)}return cache}
function imagePreviewFor(sessionId,index){const value=sentImagePreviews.get(String(sessionId||''))?.get(index)||[];return Array.isArray(value)?value:(value?[value]:[])}
function messageTextWithAttachments(text,attachments){
  const lines=(Array.isArray(attachments)?attachments:[]).map((item,index)=>item?.full_path?`${index+1}. Имя: ${JSON.stringify(String(item.name||''))}; полный путь: ${JSON.stringify(String(item.full_path))}`:'').filter(Boolean);
  if(!lines.length)return String(text||'');
  return `${String(text||'')}\n\nВложения сохранены в рабочей папке активного чата. Фактическое имя и полный путь каждого файла (в порядке очереди):\n${lines.join('\n')}`
}
function reconcileImagePreviews(stateObj){
  const sessionId=String(stateObj.session_id||''),messages=Array.isArray(stateObj.messages)?stateObj.messages:[],cache=imagePreviewCache(sessionId);
  for(let q=0;q<queuedImagePreviews.length;){
    const candidate=queuedImagePreviews[q];
    if(candidate.sessionId&&candidate.sessionId!==sessionId){q++;continue}
    let target=-1;const start=Math.max(0,candidate.baselineCount||0);
    for(let i=messages.length-1;i>=start;i--){const m=messages[i];if(m?.role==='user'&&m.has_image&&!cache.has(i)&&String(m.content||'').trim()===candidate.text){target=i;break}}
    if(target<0){q++;continue}
    cache.set(target,candidate.urls);candidate.bound=true;candidate.sessionId=sessionId;candidate.messageIndex=target;queuedImagePreviews.splice(q,1)
  }
}
function queueImagePreview(text,urls,baselineCount){
  const list=Array.isArray(urls)?urls.filter(Boolean):(urls?[urls]:[]);if(!list.length)return null;
  const candidate={sessionId:String(state?.session_id||''),text:String(text||''),urls:list.slice(),baselineCount:Math.max(0,Number(baselineCount)||0),bound:false};queuedImagePreviews.push(candidate);return candidate
}
function discardQueuedImagePreview(candidate){const index=queuedImagePreviews.indexOf(candidate);if(index>=0)queuedImagePreviews.splice(index,1)}
async function api(path, options={}){
  const headers={...(options.headers||{})};
  if(options.method==='POST'){
    headers['X-CSRF-Token']=CSRF;
    if(!(options.body instanceof FormData))headers['Content-Type']='application/json';
  }
  const r=await fetch(path,{...options,headers});
  const data=await r.json().catch(()=>({error:'Ответ сервера не JSON'}));
  if(!r.ok){const error=new Error(data.error||('HTTP '+r.status));error.status=r.status;throw error}
  return data;
}
function setVoiceStatus(text,error=false){const el=$('voiceStatus');if(!el)return;el.textContent=String(text||'');el.classList.toggle('error',!!error)}
function updateVoiceSpeakerList(voices=[]){
  const select=$('voiceSpeaker'),saved=(()=>{try{return localStorage.getItem('aiWebVoiceSpeaker')||''}catch{return''}})();
  if(!select)return;select.replaceChildren();const automatic=document.createElement('option');automatic.value='';automatic.textContent='Авто';select.append(automatic);
  for(const item of Array.isArray(voices)?voices:[]){const name=typeof item==='string'?item:String(item?.voice_id||item?.id||item?.name||item?.voice||'');if(!name)continue;const option=document.createElement('option');option.value=name;option.textContent=name;select.append(option)}
  select.value=Array.from(select.options).some(option=>option.value===saved)?saved:'';
  select.disabled=voiceCapabilities?.tts===false;
}
async function refreshVoiceCapabilities(force=false){
  if(voiceStatusProbe)return;
  if(!force&&Date.now()-voiceLastProbeAt<15000)return;
  voiceStatusProbe=true;voiceLastProbeAt=Date.now();
  try{voiceCapabilities=await api('/api/voice/status');updateVoiceSpeakerList(voiceCapabilities.voices||[]);if(!voiceRequestBusy&&!voiceRecording&&!voiceStopping)setVoiceStatus(voiceCapabilities.message||'Голосовой статус получен.',!voiceCapabilities.ready)}
  catch(error){voiceCapabilities={ready:false,transcribe:false,tts:false,voices:[]};updateVoiceSpeakerList([]);if(!voiceRequestBusy&&!voiceRecording&&!voiceStopping)setVoiceStatus(error.message||'Не удалось проверить локальные голосовые модели.',true)}
  finally{voiceStatusProbe=false;syncComposer()}
}
$('voiceSpeaker').addEventListener('change',()=>{try{localStorage.setItem('aiWebVoiceSpeaker',$('voiceSpeaker').value)}catch{}});
function setVoiceRequestBusy(value){voiceRequestBusy=!!value;syncComposer()}
function writeWav16(samples,sampleRate=16000){
  const dataBytes=samples.length*2,buffer=new ArrayBuffer(44+dataBytes),view=new DataView(buffer);
  const writeString=(offset,text)=>{for(let i=0;i<text.length;i++)view.setUint8(offset+i,text.charCodeAt(i))};
  writeString(0,'RIFF');view.setUint32(4,36+dataBytes,true);writeString(8,'WAVE');writeString(12,'fmt ');view.setUint32(16,16,true);view.setUint16(20,1,true);view.setUint16(22,1,true);view.setUint32(24,sampleRate,true);view.setUint32(28,sampleRate*2,true);view.setUint16(32,2,true);view.setUint16(34,16,true);writeString(36,'data');view.setUint32(40,dataBytes,true);
  for(let i=0;i<samples.length;i++){const sample=Math.max(-1,Math.min(1,samples[i]||0));view.setInt16(44+i*2,sample<0?sample*32768:sample*32767,true)}
  return new Blob([buffer],{type:'audio/wav'})
}
function linearResample(samples,sourceRate,targetRate){const length=Math.max(1,Math.round(samples.length*targetRate/sourceRate)),out=new Float32Array(length),ratio=sourceRate/targetRate;for(let i=0;i<length;i++){const at=i*ratio,left=Math.min(samples.length-1,Math.floor(at)),right=Math.min(samples.length-1,left+1),mix=at-left;out[i]=samples[left]*(1-mix)+samples[right]*mix}return out}
async function recordedBlobToWav(blob){
  if(!blob||!blob.size)throw new Error('Запись пуста.');
  const AudioContextClass=window.AudioContext||window.webkitAudioContext;if(!AudioContextClass)throw new Error('В этом браузере недоступна локальная обработка аудио.');
  const context=new AudioContextClass();
  try{
    const decoded=await context.decodeAudioData(await blob.arrayBuffer());if(!decoded.length||!decoded.numberOfChannels)throw new Error('Не удалось прочитать аудиозапись.');
    const mono=new Float32Array(decoded.length),channels=decoded.numberOfChannels;
    for(let channel=0;channel<channels;channel++){const data=decoded.getChannelData(channel),scale=1/channels;for(let i=0;i<mono.length;i++)mono[i]+=data[i]*scale}
    let samples=mono;
    if(decoded.sampleRate!==16000){
      try{
        if(window.OfflineAudioContext||window.webkitOfflineAudioContext){const Offline=window.OfflineAudioContext||window.webkitOfflineAudioContext,targetLength=Math.max(1,Math.ceil(decoded.length*16000/decoded.sampleRate)),offline=new Offline(1,targetLength,16000),input=offline.createBuffer(1,mono.length,decoded.sampleRate);input.copyToChannel(mono,0);const source=offline.createBufferSource();source.buffer=input;source.connect(offline.destination);source.start(0);const result=await offline.startRendering();samples=result.getChannelData(0).slice()}
        else samples=linearResample(mono,decoded.sampleRate,16000)
      }catch{samples=linearResample(mono,decoded.sampleRate,16000)}
    }
    if(samples.length>16000*120)throw new Error('Запись длиннее двух минут.');
    return writeWav16(samples,16000)
  }finally{try{await context.close()}catch{}}
}
function arrayBufferToBase64(buffer){const bytes=new Uint8Array(buffer);let binary='';const chunk=0x8000;for(let start=0;start<bytes.length;start+=chunk)binary+=String.fromCharCode(...bytes.subarray(start,Math.min(start+chunk,bytes.length)));return btoa(binary)}
function closeMicStream(){if(voiceMaxTimer){clearTimeout(voiceMaxTimer);voiceMaxTimer=null}if(voiceStream){for(const track of voiceStream.getTracks())track.stop();voiceStream=null}}
function stopVoiceRecording(){if(!voiceRecorder||voiceStopping||voiceRecorder.state==='inactive')return;voiceStopping=true;setVoiceStatus('Завершаю запись…');syncComposer();try{voiceRecorder.stop()}catch(error){voiceStopping=false;voiceRecording=false;voiceRecorder=null;voiceChunks=[];closeMicStream();setVoiceRequestBusy(false);setVoiceStatus(error.message||'Не удалось остановить запись.',true)}}
async function startVoiceRecording(){
  if(!modelReady){note('Сначала дождись готовности KoboldCpp.');return}
  if(busy||submitting||translationBusy||uploadingFiles||voiceRequestBusy||voiceRecording||voiceStopping){note('Дождись завершения текущего действия перед записью.');return}
  if(!voiceCapabilities?.ready||voiceCapabilities.transcribe===false){note('Локальное распознавание пока недоступно. Проверь KoboldCpp и модели по инструкции VOICE_SETUP_RU.md.');return}
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){note('Этот браузер не поддерживает локальную запись микрофона. Используй актуальный Chrome, Edge или Firefox на localhost.');return}
  try{
    voiceStream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    const mimeCandidates=['audio/webm;codecs=opus','audio/webm','audio/mp4'];let options={};if(MediaRecorder.isTypeSupported){const mime=mimeCandidates.find(type=>MediaRecorder.isTypeSupported(type));if(mime)options.mimeType=mime}
    voiceRecorder=new MediaRecorder(voiceStream,options);voiceChunks=[];voiceStopping=false;voiceRecording=true;
    voiceRecorder.ondataavailable=event=>{if(event.data?.size)voiceChunks.push(event.data)};
    voiceRecorder.onerror=()=>{setVoiceStatus('Ошибка записи микрофона.',true)};
    voiceRecorder.onstop=()=>{const blob=new Blob(voiceChunks,{type:voiceRecorder?.mimeType||voiceChunks[0]?.type||'audio/webm'});voiceChunks=[];voiceRecorder=null;voiceRecording=false;voiceStopping=false;closeMicStream();setVoiceRequestBusy(true);void processVoiceRecording(blob)};
    voiceRecorder.start(250);setVoiceStatus('Запись… нажми ⏹, когда закончишь говорить. Запись обрабатывается только на этом компьютере.');syncComposer();
    voiceMaxTimer=setTimeout(()=>{if(voiceRecording){setVoiceStatus('Достигнут лимит записи 2 минуты; распознаю…');stopVoiceRecording()}},120000)
  }catch(error){closeMicStream();voiceRecorder=null;voiceRecording=false;voiceStopping=false;syncComposer();const denied=error?.name==='NotAllowedError'||error?.name==='PermissionDeniedError';setVoiceStatus(denied?'Нет разрешения на микрофон. Разреши его для localhost и попробуй снова.':(error.message||'Не удалось открыть микрофон.'),true);note(denied?'Разреши доступ к микрофону для localhost в настройках браузера.':(error.message||'Не удалось открыть микрофон.'))}
}
async function processVoiceRecording(blob){
  try{
    setVoiceStatus('Локально преобразую запись в WAV и распознаю русскую речь…');const wav=await recordedBlobToWav(blob);if(wav.size>8*1024*1024)throw new Error('WAV-запись больше лимита 8 МБ. Скажи короче.');const audioData=arrayBufferToBase64(await wav.arrayBuffer());
    const result=await api('/api/voice/transcribe',{method:'POST',body:JSON.stringify({audio_data:audioData})}),transcript=String(result.text||'').trim();
    if(!transcript){setVoiceStatus('Речь не разобрана. Попробуй говорить ближе к микрофону или чуть медленнее.',true);note('Локальная модель не распознала речь.');return}
    const prompt=$('prompt'),draft=prompt.value.trim();prompt.value=draft?`${draft}\n${transcript}`:transcript;
    if(!modelReady){setVoiceStatus('Речь распознана и оставлена в поле ввода: KoboldCpp сейчас не готов. Отправь текст после восстановления модели.',true);note('Текст распознан и оставлен в поле ввода; дождись готовности KoboldCpp и отправь его.');return}
    setVoiceStatus(`Распознано: ${transcript.slice(0,180)}${transcript.length>180?'…':''} · отправляю в локальный чат.`);
    setVoiceRequestBusy(false);voiceAutoSpeakAfterTurn=true;$('compose').requestSubmit()
  }catch(error){voiceAutoSpeakAfterTurn=false;voiceAutoSpeakSessionId='';setVoiceStatus(error.message||'Не удалось распознать запись.',true);note(error.message||'Не удалось распознать запись.')}
  finally{if(voiceRequestBusy)setVoiceRequestBusy(false)}
}
function speechPlainText(source){
  let text=String(source||'').replace(/```[\s\S]*?```/g,' Кодовый блок пропущен. ').replace(/`([^`]+)`/g,'$1').replace(/!\[([^\]]*)\]\([^)]*\)/g,' ').replace(/\[([^\]]+)\]\([^)]*\)/g,'$1').replace(/^\s{0,3}#{1,6}\s*/gm,'').replace(/^\s*>+\s?/gm,'').replace(/^\s*[-+*]\s+/gm,'').replace(/^\s*\d+[.)]\s+/gm,'').replace(/[*_~]{1,3}/g,'').replace(/\|/g,' ').replace(/\n{3,}/g,'\n\n').trim();
  if(text.length>7900)text=text.slice(0,7800).replace(/\s+\S*$/,'')+' … Длинный ответ сокращён для озвучки.';return text
}
async function playVoiceBlob(blob){
  const player=$('voiceAudio');if(lastVoiceObjectUrl){URL.revokeObjectURL(lastVoiceObjectUrl);lastVoiceObjectUrl=''}
  lastVoiceObjectUrl=URL.createObjectURL(blob);player.src=lastVoiceObjectUrl;player.hidden=false;player.load();
  try{await player.play();setVoiceStatus('Ответ озвучивается локально. Используй плеер ниже, чтобы поставить на паузу или повторить.')}
  catch{setVoiceStatus('Аудио готово. Если воспроизведение не началось, нажми ▶ в плеере ниже.')}
}
async function synthesizeAndPlay(text){
  const spoken=speechPlainText(text);if(!spoken){setVoiceStatus('В ответе нет текста для озвучки.',true);return}
  if(voiceCapabilities?.tts===false){setVoiceStatus('В KoboldCpp не загружена локальная модель озвучки. См. VOICE_SETUP_RU.md.',true);return}
  if(voiceRequestBusy){note('Дождись завершения текущей операции с голосом.');return}
  setVoiceRequestBusy(true);setVoiceStatus('Генерирую русскую речь локальной моделью KoboldCpp…');
  try{const headers={'X-CSRF-Token':CSRF,'Content-Type':'application/json'},response=await fetch('/api/voice/speech',{method:'POST',headers,body:JSON.stringify({text:spoken,voice:$('voiceSpeaker').value||''})});if(!response.ok){const data=await response.json().catch(()=>({}));throw new Error(data.error||`HTTP ${response.status}`)}const blob=await response.blob();if(!blob.size)throw new Error('Модель озвучки вернула пустой аудиофайл.');setVoiceRequestBusy(false);await playVoiceBlob(blob)}
  catch(error){setVoiceStatus(error.message||'Не удалось синтезировать речь.',true);note(error.message||'Не удалось синтезировать речь.')}
  finally{if(voiceRequestBusy)setVoiceRequestBusy(false)}
}
$('messages').addEventListener('click',event=>{const button=event.target.closest?.('.speakMessage');if(!button)return;const index=Number(button.dataset.messageIndex),message=state?.messages?.[index];if(message?.role==='assistant')void synthesizeAndPlay(message.content||'')});
async function autoSpeakVoiceAnswer(){
  const expectedSession=voiceAutoSpeakSessionId,baseline=voiceAutoSpeakBaselineCount;voiceAutoSpeakSessionId='';
  const currentSession=String(state?.session_id||''),messages=Array.isArray(state?.messages)?state.messages:[];
  const answer=currentSession===expectedSession?messages.slice(Math.max(0,baseline)).reverse().find(message=>message?.role==='assistant'&&String(message.content||'').trim()):null;
  if(!answer){setVoiceStatus('Чат ответил, но не удалось найти новый текст для озвучки.',true);return}
  await synthesizeAndPlay(answer.content||'')
}
$('voiceBtn').onclick=()=>{if(voiceRecording)stopVoiceRecording();else void startVoiceRecording()};
function makeDetails(title,body){const d=document.createElement('details');d.className='detailsBox';d.open=true;const s=document.createElement('summary');s.textContent=title;d.append(s);const p=document.createElement('pre');p.textContent=body||'Нет данных для этого ответа.';d.append(p);return d}
function selectionTextRoot(root,node){const element=node?.nodeType===1?node:node?.parentElement;const container=element?.closest('.logs,.messageText,.reasoningBody,.activity-io-body');return container&&root.contains(container)?container:null}
function textOffsetWithin(root,node,index){const range=document.createRange();range.selectNodeContents(root);range.setEnd(node,index);return range.toString().length}
function captureSelectionIn(root){const selection=window.getSelection();if(!root||!selection||selection.isCollapsed||!selection.anchorNode||!selection.focusNode||!root.contains(selection.anchorNode)||!root.contains(selection.focusNode))return null;return{anchor:textOffsetWithin(root,selection.anchorNode,selection.anchorOffset),focus:textOffsetWithin(root,selection.focusNode,selection.focusOffset),text:selection.toString()}}
function captureTextSelection(root){const selection=window.getSelection();if(!selection||selection.isCollapsed||!selection.anchorNode||!selection.focusNode)return null;const anchorRoot=selectionTextRoot(root,selection.anchorNode),focusRoot=selectionTextRoot(root,selection.focusNode);if(!anchorRoot||anchorRoot!==focusRoot)return null;const kind=anchorRoot.classList.contains('reasoningBody')?'reasoningBody':anchorRoot.classList.contains('activity-io-body')?'activityIoBody':'messageText',row=anchorRoot.closest('.msg'),rows=Array.from(root.querySelectorAll('.msg'));if(root.matches?.('.msg'))rows.unshift(root);return{kind,activityId:kind==='reasoningBody'?anchorRoot.dataset.activityId||'':'',toolId:kind==='activityIoBody'?anchorRoot.dataset.toolId||'':'',ioKind:kind==='activityIoBody'?anchorRoot.dataset.ioKind||'':'',anchor:textOffsetWithin(anchorRoot,selection.anchorNode,selection.anchorOffset),focus:textOffsetWithin(anchorRoot,selection.focusNode,selection.focusOffset),text:selection.toString(),pending:row?.id==='pendingMessage',rowIndex:rows.indexOf(row),role:row?.classList.contains('user')?'user':'assistant'}}
function textPointAt(root,offset){const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let remaining=Math.max(0,offset),node,last=null;while((node=walker.nextNode())){last=node;const length=node.nodeValue.length;if(remaining<=length)return{node,offset:remaining};remaining-=length}return last?{node:last,offset:last.nodeValue.length}:{node:root,offset:root.childNodes.length}}
function adjustedSelectionOffsets(root,snapshot){const value=root.textContent||'',start=Math.min(snapshot.anchor,snapshot.focus),end=Math.max(snapshot.anchor,snapshot.focus),wanted=String(snapshot.text||'');let anchor=Math.min(snapshot.anchor,value.length),focus=Math.min(snapshot.focus,value.length);if(wanted&&value.slice(start,end)!==wanted){let best=-1,distance=Infinity,from=0;while((from=value.indexOf(wanted,from))!==-1){const d=Math.abs(from-start);if(d<distance){best=from;distance=d}from++}if(best<0){if(root.classList?.contains('messageText'))return{anchor,focus};return null}const forward=snapshot.anchor<=snapshot.focus;anchor=forward?best:best+wanted.length;focus=forward?best+wanted.length:best}return{anchor,focus}}
function restoreSelectionIn(root,snapshot){if(!root||!snapshot)return false;const offsets=adjustedSelectionOffsets(root,snapshot);if(!offsets)return false;const anchor=textPointAt(root,offsets.anchor),focus=textPointAt(root,offsets.focus),selection=window.getSelection();if(!selection)return false;if(selection.setBaseAndExtent)selection.setBaseAndExtent(anchor.node,anchor.offset,focus.node,focus.offset);else{const range=document.createRange();range.setStart(anchor.node,anchor.offset);range.setEnd(focus.node,focus.offset);selection.removeAllRanges();selection.addRange(range)}return true}
function restoreTextSelection(root,snapshot){if(!snapshot)return;let scope=root;if(root.id==='messages'){const rows=Array.from(root.querySelectorAll('.msg'));if(snapshot.pending){scope=root.querySelector('#pendingMessage')||rows.filter(row=>row.classList.contains('assistant')&&!row.classList.contains('pending')).pop()||null}else{scope=rows[snapshot.rowIndex]||null;if(scope&&snapshot.role&&!scope.classList.contains(snapshot.role))scope=rows.find(row=>row.classList.contains(snapshot.role))||scope}}if(!scope)return;let container=null;if(snapshot.kind==='reasoningBody'){const bodies=Array.from(scope.querySelectorAll?.('.reasoningBody')||[]);container=snapshot.activityId?bodies.find(node=>node.dataset.activityId===snapshot.activityId):bodies[0]||null;if(!container&&!snapshot.activityId){const details=scope.querySelector?.('.activity-thought');if(details)details.open=true;container=scope.querySelector?.('.reasoningBody')}}else if(snapshot.kind==='activityIoBody'){container=Array.from(scope.querySelectorAll?.('.activity-io-body')||[]).find(node=>node.dataset.toolId===snapshot.toolId&&node.dataset.ioKind===snapshot.ioKind)||null}else{container=scope.matches?.('.messageText')?scope:scope.querySelector?.('.messageText')}if(container){for(let parent=container.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true}restoreSelectionIn(container,snapshot)}
function selectionZone(node){const element=node?.nodeType===1?node:node?.parentElement;return element?.closest('.logs,.messageText,.reasoningBody,.activity-io-body')||null}
function selectionWithin(root){const selection=window.getSelection();return!!root&&!!selection&&!selection.isCollapsed&&!!selection.anchorNode&&!!selection.focusNode&&root.contains(selection.anchorNode)&&root.contains(selection.focusNode)}
document.addEventListener('selectionchange',()=>{const selection=window.getSelection();if(!selection||selection.isCollapsed)return;const anchor=selectionZone(selection.anchorNode),focus=selectionZone(selection.focusNode);if((anchor||focus)&&anchor!==focus)selection.removeAllRanges()});
function createPendingTurn(){return{content:'',reasoning:'',tools:[],activity:[],currentThought:null,phaseStartedAt:Date.now(),activityCounter:0}}
function validSeconds(value){if(value===null||value===undefined||value==='')return null;const n=Number(value);return Number.isFinite(n)&&n>=0?n:null}
function thoughtDuration(seconds){const n=validSeconds(seconds);if(n===null)return'';const whole=Math.max(1,Math.round(n));return `${whole} с`}
function toolDuration(seconds,running=false){if(running)return'выполняется';const n=validSeconds(seconds);if(n===null)return'';if(n<1)return `${Math.max(1,Math.round(n*1000))} мс`;return `${n<10?n.toFixed(1):Math.round(n)} с`}
function activityCategory(tool){const name=String(tool?.name||'').toLowerCase();if(name==='run_command'||name==='run_tests')return'commands';if(name==='web_fetch'||name==='read_image')return'reads';if(name==='web_search')return'search';if(name==='run_agent')return'agents';return'tools'}
function activityGroupTitle(category,count){if(category==='commands')return`Команды: ${count}`;if(category==='reads')return`Чтение: ${count}`;if(category==='search')return`Поиск: ${count}`;if(category==='agents')return`Субагенты: ${count}`;return`Инструменты: ${count}`}
function activityToolTitle(tool){const name=String(tool?.name||'tool');if(name==='run_command')return'Терминал';if(name==='run_tests')return'Запуск тестов';if(name==='web_fetch')return'Чтение страницы';if(name==='web_search')return'Поиск в интернете';if(name==='run_agent')return'Субагент';if(name==='read_image')return'Чтение изображения';if(name==='blender')return'Blender';return`Инструмент: ${name}`}
function activityToolInput(tool){const args=tool?.args&&typeof tool.args==='object'?tool.args:{};const name=String(tool?.name||'');const keys={run_command:'command',run_tests:'path',web_search:'query',web_fetch:'url',run_agent:'task',read_image:'path'};const key=keys[name];if(key&&args[key]!==undefined)return String(args[key]||'');try{return JSON.stringify(args,null,2)||'(нет входных данных)'}catch{return String(args)}}
function activityToolOutput(tool){const streamed=String(tool?.streamText||'');if(streamed.trim())return streamed;const result=String(tool?.result||'');return result.replace(/^exit_code=-?\d+\n/,'')}
function activityToolFailed(tool){if(String(tool?.status||'')==='blocked')return true;const result=String(tool?.result||'');const exit=result.match(/^exit_code=(-?\d+)/m);if(exit)return Number(exit[1])!==0;return /^(?:Ошибка|ЗАПРЕЩЕНО|Пользователь ОТКЛОНИЛ)/i.test(result.trim())}
function normalizeActivity(source){const tools=Array.isArray(source?.tools)?source.tools:[],raw=Array.isArray(source?.activity)?source.activity:[],out=[],used=new Set();const hasEvents=raw.some(x=>x&&['thought','tool'].includes(x.kind));if(hasEvents){for(const item of raw){if(!item||typeof item!=='object')continue;if(item.kind==='thought'){out.push({...item,kind:'thought',id:String(item.id||`thought-${out.length}`),text:String(item.text||'')});continue}if(item.kind==='tool'){const id=String(item.tool_id||'');let tool=tools.find(x=>String(x?.id||'')===id&&!used.has(String(x?.id||'')));if(!tool)tool=tools.find(x=>!used.has(String(x?.id||'')));if(tool){used.add(String(tool.id||''));out.push({kind:'tool',tool_id:String(tool.id||id),tool})}}}if(!out.some(x=>x.kind==='thought')&&String(source?.reasoning||'').trim())out.unshift({kind:'thought',id:'legacy-thought',text:String(source.reasoning),elapsed:null,status:'done'});for(const tool of tools){const id=String(tool?.id||'');if(!used.has(id)){used.add(id);out.push({kind:'tool',tool_id:id,tool})}}return out}if(String(source?.reasoning||'').trim())out.push({kind:'thought',id:'legacy-thought',text:String(source.reasoning),elapsed:null,status:'done'});for(const tool of tools)out.push({kind:'tool',tool_id:String(tool?.id||`tool-${out.length}`),tool});return out}
function activityDisclosureSnapshot(root){const states={};root?.querySelectorAll('details[data-activity-key]')?.forEach(d=>{states[d.dataset.activityKey]=d.open});return states}
function activityScrollSnapshot(root){const states={};root?.querySelectorAll('.activity-output-body[data-tool-id]')?.forEach(p=>{states[p.dataset.toolId]={top:p.scrollTop,bottom:p.scrollTop+p.clientHeight>=p.scrollHeight-24}});return states}
function activitySummary(iconText,title,meta=''){const s=document.createElement('summary');s.className='activity-summary';const chevron=document.createElement('span');chevron.className='activity-chevron';chevron.setAttribute('aria-hidden','true');chevron.textContent='›';const icon=document.createElement('span');icon.className='activity-icon';icon.setAttribute('aria-hidden','true');icon.textContent=iconText;const label=document.createElement('span');label.className='activity-title';label.textContent=title;s.append(chevron,icon,label);if(meta){const extra=document.createElement('span');extra.className='activity-meta';extra.textContent=meta;s.append(extra)}return s}
function makeActivityPanel(label,value,toolId,kind,placeholder=''){const section=document.createElement('section');section.className='activity-io';const head=document.createElement('header');head.className='activity-io-head';const caption=document.createElement('span');caption.textContent=label;head.append(caption);const copy=document.createElement('button');copy.type='button';copy.className='activity-copy';copy.textContent='▢';copy.title=`Копировать: ${label.toLowerCase()}`;copy.setAttribute('aria-label',`Копировать: ${label.toLowerCase()}`);copy.onclick=async()=>{const text=String(value||'');if(!text)return;try{await copyText(text);copy.textContent='✓';setTimeout(()=>{if(copy.isConnected)copy.textContent='▢'},1200)}catch{note('Копирование недоступно')}};head.append(copy);const pre=document.createElement('pre');pre.className='activity-io-body'+(kind==='output'?' activity-output-body':'');pre.textContent=String(value||'')||placeholder;pre.dataset.toolId=String(toolId||'');pre.dataset.ioKind=kind||'';section.append(head,pre);return section}
function fileLanguage(path){const name=String(path||'').split(/[\\/]/).pop()||'',match=name.match(/\.([A-Za-z0-9]+)$/),ext=match?match[1].toLowerCase():'',names={py:'PYTHON',js:'JAVASCRIPT',mjs:'JAVASCRIPT',cjs:'JAVASCRIPT',ts:'TYPESCRIPT',tsx:'TYPESCRIPT',jsx:'JAVASCRIPT',html:'HTML',htm:'HTML',css:'CSS',json:'JSON',md:'MARKDOWN',sh:'SHELL',bash:'SHELL',bat:'BATCH',cmd:'BATCH',ps1:'POWERSHELL',rs:'RUST',go:'GO',java:'JAVA',kt:'KOTLIN',c:'C',h:'C',cpp:'C++',hpp:'C++',yml:'YAML',yaml:'YAML',toml:'TOML',xml:'XML',sql:'SQL'};return names[ext]||(ext?ext.toUpperCase():'TEXT')}
function fileChangeCopyButton(text,label){const button=document.createElement('button');button.type='button';button.className='file-change-copy';button.textContent='▢';button.title=`Копировать: ${label}`;button.setAttribute('aria-label',`Копировать: ${label}`);button.onclick=async()=>{try{await copyText(String(text||''));button.textContent='✓';setTimeout(()=>{if(button.isConnected)button.textContent='▢'},1200)}catch{note('Копирование недоступно')}};return button}
function makeFileChangeCards(change){const action=String(change?.action||''),path=String(change?.path||'file');if(action==='edit'){const card=document.createElement('section');card.className='file-change-card file-change-edit';const head=document.createElement('header');head.className='file-change-head';const icon=document.createElement('span');icon.className='file-change-icon';icon.textContent='✎';const title=document.createElement('span');title.className='file-change-title';title.textContent=`Изменён: ${path}`;head.append(icon,title);const stats=document.createElement('span');stats.className='file-change-stats';stats.textContent=`+${Number(change.added)||0} −${Number(change.removed)||0}`;head.append(stats,fileChangeCopyButton(change.diff,'diff'));card.append(head);const pre=document.createElement('pre');pre.className='file-change-diff';const lines=String(change.diff||'').split('\n');lines.forEach((line,index)=>{const row=document.createElement('span');row.className=line.startsWith('+++')||line.startsWith('---')||line.startsWith('@@')?'diff-meta':line.startsWith('+')?'diff-added':line.startsWith('-')?'diff-removed':'diff-context';row.textContent=line||' ';pre.append(row);if(index<lines.length-1)pre.append(document.createTextNode('\n'))});card.append(pre);if(change.truncated){const noteText=document.createElement('div');noteText.className='file-change-note';noteText.textContent='Предпросмотр изменений сокращён';card.append(noteText)}return[card]}if(action==='create'){const info=document.createElement('section');info.className='file-change-card file-change-created';const infoHead=document.createElement('header');infoHead.className='file-change-head';const icon=document.createElement('span');icon.className='file-change-icon';icon.textContent='＋';const title=document.createElement('span');title.className='file-change-title';title.textContent=`Создан: ${path}`;const language=document.createElement('span');language.className='file-language';language.textContent=fileLanguage(path);infoHead.append(icon,title,language);info.append(infoHead);const code=document.createElement('section');code.className='file-change-card file-change-created-code';const codeHead=document.createElement('header');codeHead.className='file-change-head';const caption=document.createElement('span');caption.className='file-change-title';caption.textContent='Содержимое нового файла';codeHead.append(caption,fileChangeCopyButton(change.content,'file content'));code.append(codeHead);const pre=document.createElement('pre');pre.className='file-change-code';pre.textContent=String(change.content||'')||(change.content===''?'(пустой файл)':'(предпросмотр отсутствует)');code.append(pre);if(change.truncated){const noteText=document.createElement('div');noteText.className='file-change-note';noteText.textContent='Предпросмотр файла сокращён';code.append(noteText)}return[info,code]}return[]}
function makeActivityTool(tool,disclosures={},defaultOpen=false){const id=String(tool?.id||`tool-${Math.random().toString(16).slice(2)}`),name=String(tool?.name||'tool'),running=String(tool?.status||'')==='running',failed=activityToolFailed(tool),d=document.createElement('details');d.className='activity-tool';d.dataset.activityKey=`tool:${id}`;const elapsed=toolDuration(tool?.elapsed,running);const statusIcon=running?'…':failed?'×':'✓';const statusClass=running?'running':failed?'failed':'done';const summary=activitySummary('↳',activityToolTitle(tool),[statusIcon,elapsed].filter(Boolean).join(' · '));summary.querySelector('.activity-icon').classList.add('activity-tool-icon');summary.querySelector('.activity-meta')?.classList.add(statusClass);d.append(summary);const body=document.createElement('div');body.className='activity-tool-body';body.dataset.toolId=id;const input=activityToolInput(tool),output=activityToolOutput(tool),command=name==='run_command';const inputLabel=command?'КОМАНДА':name==='web_search'?'ЗАПРОС':name==='web_fetch'?'АДРЕС':(name==='run_tests'||name==='read_image')?'ПУТЬ':'ВВОД';const outputLabel=command?'ВЫВОД':name==='web_search'||name==='web_fetch'||name==='read_image'?'РЕЗУЛЬТАТ':'ВЫВОД';body.append(makeActivityPanel(inputLabel,input,id,'input',running?'Ожидание входных данных…':'(нет входных данных)'));body.append(makeActivityPanel(outputLabel,output,id,'output',running?'Ожидание результата…':'(нет результата)'));for(const change of Array.isArray(tool?.fileChanges)?tool.fileChanges.slice(0,4):[])for(const card of makeFileChangeCards(change))body.append(card);d.append(body);d.open=Object.prototype.hasOwnProperty.call(disclosures,`tool:${id}`)?!!disclosures[`tool:${id}`]:running||defaultOpen;return d}
function makeActivityTimeline(source,{live=false,disclosures={}}={}){const items=normalizeActivity(source);if(!items.length)return null;const feed=document.createElement('div');feed.className='activity-feed';feed.setAttribute('aria-label','Размышления и действия');const lastToolIndex=items.map(x=>x.kind).lastIndexOf('tool');for(let i=0;i<items.length;){const item=items[i];if(item.kind==='thought'){const key=`thought:${item.id}`,d=document.createElement('details');d.className='activity-thought';d.dataset.activityKey=key;d.dataset.activityId=String(item.id);const active=String(item.status||'')==='running';let elapsed=validSeconds(item.elapsed);if(active&&Number.isFinite(item.startedAt))elapsed=Math.max(0,(Date.now()-item.startedAt)/1000);const title=active?'Размышляет…':elapsed===null?'Размышление':`Размышление: ${thoughtDuration(elapsed)}`;const summary=activitySummary('◉',title,active?'в процессе':'');if(active)summary.querySelector('.activity-meta')?.classList.add('running');d.append(summary);const text=document.createElement('pre');text.className='reasoningBody activity-thought-body';text.dataset.activityId=String(item.id);text.textContent=String(item.text||'')||(active?'Ожидание размышления…':'Текст размышления не получен.');d.append(text);d.open=Object.prototype.hasOwnProperty.call(disclosures,key)?!!disclosures[key]:(live&&active);feed.append(d);i++;continue}const first=item.tool;if(!first){i++;continue}const category=activityCategory(first),groupItems=[item];let j=i+1;while(j<items.length&&items[j].kind==='tool'&&activityCategory(items[j].tool)===category){groupItems.push(items[j]);j++}const firstId=String(first.id||item.tool_id||i),groupKey=`group:${category}:${firstId}`,group=document.createElement('details');group.className=`activity-group activity-${category}`;group.dataset.activityKey=groupKey;const isLatest=groupItems.some(x=>items.indexOf(x)===lastToolIndex),runningGroup=groupItems.some(x=>String(x.tool?.status||'')==='running');const groupSummary=activitySummary(category==='commands'?'>_':category==='reads'?'⌕':category==='search'?'⌕':'›',activityGroupTitle(category,groupItems.length),runningGroup?'выполняется':'');if(runningGroup)groupSummary.querySelector('.activity-meta')?.classList.add('running');group.append(groupSummary);const body=document.createElement('div');body.className='activity-group-body';groupItems.forEach((entry,index)=>{const isLatestInGroup=isLatest&&index===groupItems.length-1;body.append(makeActivityTool(entry.tool,disclosures,isLatestInGroup))});group.append(body);group.open=Object.prototype.hasOwnProperty.call(disclosures,groupKey)?!!disclosures[groupKey]:runningGroup||isLatest;feed.append(group);i=j}return feed}
function updatePendingThought(){if(!pending?.currentThought)return;const row=$('pendingMessage'),thought=pending.currentThought;const details=Array.from(row?.querySelectorAll('.activity-thought')||[]).find(d=>d.dataset.activityId===String(thought.id));if(!details){renderPending();return}const body=details.querySelector('.reasoningBody'),title=details.querySelector('.activity-title'),meta=details.querySelector('.activity-meta'),messages=$('messages'),outerScroll=messages.scrollTop,outerAtBottom=messages.scrollTop+messages.clientHeight>=messages.scrollHeight-60,selection=window.getSelection(),selectionInBody=!!selection?.anchorNode&&body?.contains(selection.anchorNode),selectionSnapshot=body?captureSelectionIn(body):null;let oldScroll=body?.scrollTop||0,innerAtBottom=!!body&&body.scrollTop+body.clientHeight>=body.scrollHeight-24;if(body){const previous=body.textContent,next=String(thought.text||'');if(previous!==next){if(next.startsWith(previous)){const delta=next.slice(previous.length);const node=body.lastChild;if(delta){if(node&&node.nodeType===Node.TEXT_NODE)node.appendData(delta);else body.append(document.createTextNode(delta))}}else body.textContent=next||'Ожидание размышления…'}}if(title)title.textContent=`Размышление: ${thoughtDuration(thought.elapsed)}`;if(meta)meta.textContent='в процессе';if(body){if(selectionInBody)body.scrollTop=oldScroll;else if(innerAtBottom)body.scrollTop=body.scrollHeight;if(selectionSnapshot)restoreSelectionIn(body,selectionSnapshot);if(!selection?.anchorNode||!messages.contains(selection.anchorNode))messages.scrollTop=outerAtBottom?messages.scrollHeight:outerScroll;else messages.scrollTop=outerScroll}}
function closePendingThought(){if(!pending?.currentThought)return;const thought=pending.currentThought;thought.elapsed=Math.max(0,(Date.now()-(thought.startedAt||Date.now()))/1000);thought.status='done';pending.currentThought=null;pending.phaseStartedAt=null}
function mergePendingThought(full){const text=String(full||'').trim();if(!text)return;let thought=pending.currentThought;if(!thought){const startedAt=Number(pending.phaseStartedAt)||Date.now();thought={kind:'thought',id:`live-thought-${++pending.activityCounter}`,text:'',startedAt,elapsed:0,status:'running'};pending.currentThought=thought;pending.activity.push(thought);pending.phaseStartedAt=null}const current=String(thought.text||'');if(!current||text.startsWith(current)){thought.text=text}else if(current.startsWith(text)){/* keep the longer streamed text */}else if(!current.trim().endsWith(text)&&!text.endsWith(current.trim()))thought.text=current+'\n\n'+text;thought.elapsed=Math.max(0,(Date.now()-(thought.startedAt||Date.now()))/1000);updatePendingThought()}
function updatePendingTool(tool){const row=$('pendingMessage');if(!row)return;const toolId=String(tool?.id||''),pre=Array.from(row.querySelectorAll('.activity-output-body')).find(p=>p.dataset.toolId===toolId);if(!pre)return;const savedSelection=captureSelectionIn(pre),nearBottom=pre.scrollTop+pre.clientHeight>=pre.scrollHeight-24,oldScroll=pre.scrollTop,next=activityToolOutput(tool)||(String(tool?.status||'')==='running'?'Ожидание результата…':'(нет результата)'),previous=pre.textContent||'';if(previous!==next){if(next.startsWith(previous)){const delta=next.slice(previous.length),node=pre.lastChild;if(delta){if(node&&node.nodeType===Node.TEXT_NODE)node.appendData(delta);else pre.append(document.createTextNode(delta))}}else pre.textContent=next}if(savedSelection||!nearBottom)pre.scrollTop=oldScroll;else pre.scrollTop=pre.scrollHeight;if(savedSelection)restoreSelectionIn(pre,savedSelection)}
function pendingText(raw){const clean=String(raw||'').replace(/<tool>[\s\S]*?(?:<\/tool>|$)/gi,'').trim();return clean||(!raw?'…':'Вызов инструмента…')}
function markdownHref(raw){
  const value=String(raw||'').trim().replace(/&amp;/g,'&');
  if(!/^(https?:\/\/|mailto:)/i.test(value))return null;
  try{const url=new URL(value);return ['http:','https:','mailto:'].includes(url.protocol)?url.href:null}catch{return null}
}
function inlineMarkdown(raw){
  const saved=[];const hold=html=>`\uE000${saved.push(html)-1}\uE001`;
  let s=String(raw??'');
  s=s.replace(/(`+)([^`\n]*?)\1/g,(_m,_ticks,code)=>hold(`<code class="inlineCode">${esc(code)}</code>`));
  s=s.replace(/!\[([^\]]*)\]\(([^)\s]+)(?:\s+["'][^"']*["'])?\)/g,(_m,alt)=>hold(`<span class="mdImageAlt">🖼 ${esc(alt||'изображение')}</span>`));
  s=s.replace(/\[([^\]]+)\]\(([^)\s]+)(?:\s+["']([^"']*)["'])?\)/g,(_m,label,url,title='')=>{
    const href=markdownHref(url);if(!href)return label;
    const titleAttr=title?` title="${esc(title)}"`:'';
    return hold(`<a href="${esc(href)}" target="_blank" rel="noopener noreferrer"${titleAttr}>${esc(label)}</a>`);
  });
  s=esc(s);
  s=s.replace(/\*\*([^\n]+?)\*\*/g,'<strong>$1</strong>').replace(/__([^\n]+?)__/g,'<strong>$1</strong>');
  s=s.replace(/~~([^\n]+?)~~/g,'<del>$1</del>');
  s=s.replace(/(^|[\s(])\*([^\s*](?:[^*\n]*?[^\s*])?)\*(?=$|[\s).,!?:;])/g,'$1<em>$2</em>');
  s=s.replace(/(^|[\s(])_([^\s_](?:[^_\n]*?[^\s_])?)_(?=$|[\s).,!?:;])/g,'$1<em>$2</em>');
  s=s.replace(/\n/g,'<br>\n');
  return s.replace(/\uE000(\d+)\uE001/g,(_m,n)=>saved[Number(n)]??'');
}
function codeBlockHtml(code,language){
  const label=String(language||'').trim().split(/\s+/)[0].slice(0,32)||'код';
  return `<div class="codeFrame"><div class="codeHead"><span>${esc(label)}</span><button type="button" class="copyCode" title="Скопировать код">Копировать</button></div><pre><code>${esc(code)}</code></pre></div>`;
}
function tableCells(line){
  let text=String(line).trim();if(text.startsWith('|'))text=text.slice(1);if(text.endsWith('|'))text=text.slice(0,-1);
  const cells=[];let cell='';
  for(let i=0;i<text.length;i++){if(text[i]==='\\'&&text[i+1]==='|'){cell+='|';i++}else if(text[i]==='|'){cells.push(cell.trim());cell=''}else cell+=text[i]}
  cells.push(cell.trim());return cells;
}
function isTableRule(line){const cells=tableCells(line);return cells.length>1&&cells.every(c=>/^:?-{3,}:?$/.test(c.replace(/\s/g,'')))}
function renderMarkdown(raw){
  const lines=String(raw??'').replace(/\r\n?/g,'\n').split('\n'),out=[];let paragraph=[],listType=null,listItems=[];
  const flushParagraph=()=>{if(paragraph.length){out.push(`<p>${inlineMarkdown(paragraph.join('\n'))}</p>`);paragraph=[]}};
  const flushList=()=>{if(listType){out.push(`<${listType}>${listItems.map(item=>`<li>${inlineMarkdown(item)}</li>`).join('')}</${listType}>`);listType=null;listItems=[]}};
  for(let i=0;i<lines.length;){const line=lines[i];
    const fence=line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if(fence){flushParagraph();flushList();const marker=fence[1][0],min=fence[1].length,language=(fence[2]||'').trim().split(/\s+/)[0]||'';const code=[];i++;while(i<lines.length){const close=lines[i].match(/^ {0,3}(`+|~+)\s*$/);if(close&&close[1][0]===marker&&close[1].length>=min){i++;break}code.push(lines[i++])}out.push(codeBlockHtml(code.join('\n'),language));continue}
    if(!line.trim()){flushParagraph();flushList();i++;continue}
    const heading=line.match(/^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
    if(heading){flushParagraph();flushList();const level=heading[1].length;out.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);i++;continue}
    if(/^ {0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$/.test(line)){flushParagraph();flushList();out.push('<hr>');i++;continue}
    if(i+1<lines.length&&line.includes('|')&&isTableRule(lines[i+1])){
      flushParagraph();flushList();const headers=tableCells(line),rows=[];i+=2;
      while(i<lines.length&&lines[i].includes('|')&&lines[i].trim()){rows.push(tableCells(lines[i]));i++}
      const th=headers.map(cell=>`<th>${inlineMarkdown(cell)}</th>`).join('');
      const body=rows.map(row=>`<tr>${headers.map((_h,j)=>`<td>${inlineMarkdown(row[j]||'')}</td>`).join('')}</tr>`).join('');
      out.push(`<div class="mdTableWrap"><table><thead><tr>${th}</tr></thead><tbody>${body}</tbody></table></div>`);continue
    }
    if(/^ {0,3}>/.test(line)){
      flushParagraph();flushList();const quote=[];while(i<lines.length&&/^ {0,3}>/.test(lines[i]))quote.push(lines[i++].replace(/^ {0,3}> ?/,''));
      out.push(`<blockquote>${renderMarkdown(quote.join('\n'))}</blockquote>`);continue
    }
    const item=line.match(/^ {0,3}([-+*]|\d+[.)])\s+(.*)$/);
    if(item){flushParagraph();const type=/^\d/.test(item[1])?'ol':'ul';if(listType&&listType!==type)flushList();listType=type;listItems.push(item[2]);i++;continue}
    if(listType&&/^ {2,}\S/.test(line)){listItems[listItems.length-1]+='\n'+line.trim();i++;continue}
    flushList();paragraph.push(line);i++
  }
  flushParagraph();flushList();return out.join('\n')
}
async function copyText(text){
  if(navigator.clipboard&&window.isSecureContext){try{await navigator.clipboard.writeText(text);return}catch{}}
  const area=document.createElement('textarea');area.value=text;area.setAttribute('readonly','');area.style.position='fixed';area.style.left='-9999px';document.body.append(area);area.select();
  const ok=document.execCommand&&document.execCommand('copy');area.remove();if(!ok)throw new Error('Копирование недоступно')
}
$('messages').addEventListener('click',async ev=>{
  const button=ev.target.closest?.('.copyCode');if(!button)return;const code=button.closest('.codeFrame')?.querySelector('code')?.textContent||'';
  try{await copyText(code);const old=button.textContent;button.textContent='Скопировано ✓';setTimeout(()=>{if(button.isConnected)button.textContent=old},1500)}catch{note('Не удалось скопировать код. Выделите его вручную.')}
});
function renderOne(m,index,sessionId){
  const row=document.createElement('article');row.className='msg '+(m.role==='user'?'user':'assistant');
  const avatar=document.createElement('div');avatar.className='avatar';avatar.textContent=m.role==='user'?'Вы':'AI';row.append(avatar);
  const b=document.createElement('div');b.className='bubble';
  const imageUrls=m.has_image?imagePreviewFor(sessionId,index):[];
  const imageCount=Math.max(1,Number(m.image_count)||imageUrls.length||1);
  const fallbackImageText=m.has_image&&!imageUrls.length?`\n🖼️ ${imageCount>1?`${imageCount} изображения приложены`:'Изображение приложено'}`:'';
  const text=document.createElement('div');text.className='messageText';text.innerHTML=renderMarkdown((m.content||'')+fallbackImageText);b.append(text);
  if(imageUrls.length){const gallery=document.createElement('div');gallery.className='sentImages';imageUrls.forEach((src,n)=>{const image=document.createElement('img');image.className='sentImage';image.src=src;image.alt=`Прикреплённое изображение ${n+1}`;image.title='Изображение, отправленное вместе с сообщением';image.loading='lazy';image.decoding='async';image.draggable=false;gallery.append(image)});b.append(gallery)}
  const details=m.details||{};
  if(m.role==='assistant'){
    const feed=makeActivityTimeline(details);if(feed)b.append(feed);
    if(details.review){const review=document.createElement('div');review.className='activity-review';review.textContent='Проверка · '+details.review;b.append(review)}
    if(String(m.content||'').trim()){
      const tools=document.createElement('div');tools.className='msgTools';
      const speak=document.createElement('button');speak.className='iconBtn speakMessage';speak.type='button';speak.textContent='🔊 Озвучить';speak.title='Синтезировать этот ответ локально';speak.dataset.messageIndex=String(index);speak.disabled=voiceCapabilities?.tts===false;
      tools.append(speak);b.append(tools)
    }
  }else{
    const buttons=document.createElement('div');buttons.className='msgTools';const info=document.createElement('button');info.className='iconBtn';info.type='button';info.textContent='ℹ️ Детали сообщения';info.onclick=()=>{const old=b.querySelector('.userDetails');if(old){old.remove();return}const body=m.has_image?'К сообщению прикреплялось одно или несколько изображений. Для сохранённых чатов исходные байты вложений не хранятся.':'Текст пользовательского сообщения, отправленный агенту.';const d=makeDetails('ℹ️ Детали сообщения',body);d.classList.add('userDetails');b.append(d)};buttons.append(info);b.append(buttons);
  }
  row.append(b);return row;
}
function renderPending(){
  const messages=$('messages'),scrollTopBefore=messages.scrollTop,wasNearBottom=messages.scrollTop+messages.clientHeight>=messages.scrollHeight-60;
  const selection=window.getSelection(),selectionInMessages=!!selection?.anchorNode&&messages.contains(selection.anchorNode);
  const old=document.getElementById('pendingMessage');if(!pending){if(old)old.remove();return}
  const savedSelection=old?captureTextSelection(old):null,oldFeed=old?.querySelector('.activity-feed');
  const disclosures=activityDisclosureSnapshot(oldFeed),outputScroll=activityScrollSnapshot(oldFeed);
  let oldBody=null;if(savedSelection?.kind==='reasoningBody'&&savedSelection.activityId)oldBody=Array.from(old?.querySelectorAll('.reasoningBody')||[]).find(node=>node.dataset.activityId===savedSelection.activityId);if(!oldBody)oldBody=old?.querySelector('.reasoningBody');
  const oldScroll=oldBody?.scrollTop||0,wasAtBottom=!!oldBody&&oldBody.scrollTop+oldBody.clientHeight>=oldBody.scrollHeight-24;
  if(old)old.remove();
  const row=document.createElement('article');row.className='msg assistant pending';row.id='pendingMessage';const avatar=document.createElement('div');avatar.className='avatar';avatar.textContent='AI';row.append(avatar);
  const b=document.createElement('div');b.className='bubble';const t=document.createElement('div');t.className='messageText';t.innerHTML=renderMarkdown(pendingText(pending.content));b.append(t);
  const feed=makeActivityTimeline(pending,{live:true,disclosures});if(feed)b.append(feed);
  if(pending.review){const review=document.createElement('div');review.className='activity-review';review.textContent='Проверка · '+pending.review;b.append(review)}
  row.append(b);messages.append(row);
  const newBody=savedSelection?.activityId?Array.from(row.querySelectorAll('.reasoningBody')).find(node=>node.dataset.activityId===savedSelection.activityId):row.querySelector('.reasoningBody');
  if(newBody&&oldBody)newBody.scrollTop=(savedSelection?.kind==='reasoningBody'||!wasAtBottom)?oldScroll:newBody.scrollHeight;
  for(const [toolId,saved] of Object.entries(outputScroll)){const output=Array.from(row.querySelectorAll('.activity-output-body')).find(node=>node.dataset.toolId===toolId);if(output)output.scrollTop=saved.bottom?output.scrollHeight:saved.top}
  restoreTextSelection(row,savedSelection);
  if(newBody&&oldBody&&savedSelection?.kind==='reasoningBody')newBody.scrollTop=oldScroll;
  if(wasNearBottom&&!selectionInMessages)messages.scrollTop=messages.scrollHeight;else messages.scrollTop=scrollTopBefore;
}
function updatePendingContent(){if(!pending)return;const row=$('pendingMessage');if(!row){renderPending();return}const messages=$('messages'),scrollTopBefore=messages.scrollTop,wasNearBottom=messages.scrollTop+messages.clientHeight>=messages.scrollHeight-60,selection=window.getSelection(),selectionInMessages=!!selection?.anchorNode&&messages.contains(selection.anchorNode),savedSelection=captureTextSelection(row),text=row.querySelector('.messageText');if(!text){renderPending();return}text.innerHTML=renderMarkdown(pendingText(pending.content));if(savedSelection?.kind==='messageText')restoreTextSelection(row,savedSelection);if(selectionInMessages)messages.scrollTop=scrollTopBefore;else if(wasNearBottom)messages.scrollTop=messages.scrollHeight;else messages.scrollTop=scrollTopBefore}
function formatWorkspaceSize(bytes){const n=Math.max(0,Number(bytes)||0);if(n<1024**3)return`${(n/1024**2).toLocaleString('ru-RU',{maximumFractionDigits:1})} МБ`;return`${(n/1024**3).toLocaleString('ru-RU',{maximumFractionDigits:2})} ГБ`}
function renderWorkspaceInfo(stateObj){const el=$('workspaceInfo');el.replaceChildren();const dir=String(stateObj.workspace_dir||'');if(!dir)return;const path=document.createElement('div');path.textContent=`Папка этого чата: ${dir}`;el.append(path);const size=document.createElement('small');size.className='workspaceSize';size.textContent=`Размер папки: ${formatWorkspaceSize(stateObj.workspace_size_bytes)}`;el.append(size);const level=String(stateObj.workspace_size_level||'');if(level==='mild'||level==='high'){const marker=document.createElement('span');marker.className=`workspaceMarker ${level}`;marker.textContent=level==='high'?'⚠ Больше 3,75 ГБ':'Больше 3 ГБ';marker.title='Информационный маркер: файлы не удаляются, операции не блокируются.';el.append(marker)}}
function render(stateObj){
  const oldSession=String(state?.session_id||''),nextSession=String(stateObj?.session_id||'');
  if(oldSession&&nextSession&&oldSession!==nextSession){for(const item of selectedImages)if(item.url)URL.revokeObjectURL(item.url);selectedImages=[];selectedAttachments=[];uploadedFileObjects.clear();renderSelectedImages()}
  state=stateObj;reconcileImagePreviews(stateObj);const root=$('messages'),scrollTopBefore=root.scrollTop,wasNearBottom=root.scrollTop+root.clientHeight>=root.scrollHeight-60,selection=window.getSelection(),selectionInMessages=!!selection?.anchorNode&&root.contains(selection.anchorNode),savedSelection=captureTextSelection(root);root.replaceChildren();if(!state.messages.length){const w=document.createElement('div');w.className='welcome';w.innerHTML='<h1>Локальный чат</h1><p>Ответы поддерживают Markdown; кодовые блоки можно копировать одной кнопкой.<br>История и запросы остаются на этом компьютере.<br>У каждого чата своя рабочая папка.<br>Под ответами события и действия собраны в компактную раскрывающуюся ленту.</p>';root.append(w)}else state.messages.forEach((m,index)=>root.append(renderOne(m,index,state.session_id)));
  const list=$('sessions');list.replaceChildren();for(const s of state.sessions||[]){const btn=document.createElement('button');btn.className='session'+(s.id===state.session_id?' active':'');btn.type='button';btn.textContent=s.preview||'(без запросов)';const sm=document.createElement('small');sm.textContent=s.updated||'';btn.append(sm);btn.onclick=()=>loadSession(s.id);list.append(btn)}
  renderWorkspaceInfo(state);renderSavedFiles();$('modelInfo').textContent=`Основная: ${state.primary_model||'не определена'} · порт ${state.primary_port||5001} · ${state.reviewer_enabled?('проверяющая: '+(state.reviewer_model||'включена')+' · '+(state.reviewer_port||5002)):'без проверяющей'}`;
  $('modeBadge').textContent=state.mode||'обычный чат';$('attachWrap').style.display='block';updateFileHint();setBusy(!!state.busy);if(pending&&state.busy)renderPending();if(selectionInMessages)root.scrollTop=scrollTopBefore;else if(wasNearBottom)root.scrollTop=root.scrollHeight;else root.scrollTop=scrollTopBefore;if(savedSelection)restoreTextSelection(root,savedSelection);
}
function syncTranslator(){const button=$('translateButton'),input=$('translateText'),context=$('translateContext'),status=$('translateStatus');if(!button)return;const voiceLocked=voiceRequestBusy||voiceRecording||voiceStopping,locked=busy||submitting||translationBusy||uploadingFiles||voiceLocked||!modelReady;button.disabled=locked||!input.value.trim();input.disabled=translationBusy||voiceLocked;context.disabled=translationBusy||voiceLocked;$('translateClear').disabled=translationBusy||voiceLocked;if(translationBusy)status.textContent='Перевожу локальной моделью…';else if(voiceLocked)status.textContent='Идёт запись, распознавание или озвучка; перевод подождёт.';else if(!modelReady)status.textContent='Жду готовности локальной модели KoboldCpp…';else if(busy||submitting)status.textContent='Локальная модель занята чатом; перевод будет доступен после ответа.';else status.textContent=translationStatusMessage||'Офлайн: запрос отправляется только на KoboldCpp этого компьютера.'}
function syncComposer(){
  const voiceLocked=voiceRequestBusy||voiceRecording||voiceStopping,locked=busy||submitting||translationBusy||uploadingFiles||voiceLocked||!modelReady;
  $('sendBtn').disabled=locked;$('sendBtn').textContent=modelReady?'Отправить':'Ожидание модели';$('prompt').disabled=locked;
  $('attachBtn').disabled=busy||submitting||translationBusy||uploadingFiles||voiceLocked;
  document.querySelectorAll('#imagePreviewList .removeImageBtn').forEach(button=>button.disabled=busy||submitting||translationBusy||voiceLocked);
  document.querySelectorAll('#savedFilesList .queueFileBtn').forEach(button=>button.disabled=busy||submitting||translationBusy||uploadingFiles||voiceLocked);
  $('stopBtn').disabled=!busy;$('serverDot').classList.toggle('busy',busy||voiceLocked||!modelReady);
  const voiceBtn=$('voiceBtn'),canTranscribe=!!voiceCapabilities?.ready&&voiceCapabilities.transcribe!==false;
  voiceBtn.textContent=voiceRecording?'⏹':'🎙';voiceBtn.classList.toggle('recording',voiceRecording);voiceBtn.classList.toggle('processing',voiceRequestBusy||voiceStopping);
  voiceBtn.setAttribute('aria-label',voiceRecording?'Остановить запись голоса':'Начать запись голоса');
  voiceBtn.title=voiceRecording?'Остановить запись и распознать её локально':canTranscribe?'Локально распознать русскую речь и отправить её в чат':'Локальная модель распознавания речи не загружена';
  voiceBtn.disabled=voiceStopping||(!voiceRecording&&(!canTranscribe||busy||submitting||translationBusy||uploadingFiles||!modelReady||voiceRequestBusy));
  $('voiceSpeaker').disabled=voiceCapabilities?.tts===false||voiceRequestBusy;
  document.querySelectorAll('.speakMessage').forEach(button=>button.disabled=voiceCapabilities?.tts===false||voiceRequestBusy||voiceRecording||voiceStopping);
  syncTranslator()
}
function setBusy(v){busy=v;syncComposer();$('statusText').textContent=v?'генерация…':(modelReady?'готов':'ожидание модели…')}
function setSubmitting(v){submitting=v;syncComposer()}
function setTranslationBusy(v){translationBusy=v;syncComposer()}
function setModelReadiness(ready,message=''){modelReady=!!ready;syncComposer();if(!busy){$('statusText').textContent=modelReady?'готов':'ожидание модели…';$('statusLine').textContent=modelReady?'Готово':(message||'Жду готовности KoboldCpp…')}}
async function refreshModelReadiness(){if(readinessProbe)return;readinessProbe=true;try{const result=await api('/api/ready');setModelReadiness(!!result.ready,result.message||'Жду готовности KoboldCpp…')}catch{setModelReadiness(false,'Не удаётся проверить готовность модели. Проверь KoboldCpp и порт сервера.')}finally{readinessProbe=false}}
function setTranslatorOpen(open){const panel=$('translatePanel'),button=$('translateToggle');panel.hidden=!open;button.setAttribute('aria-expanded',String(open));if(open)$('translateText').focus()}
$('translateToggle').onclick=()=>setTranslatorOpen($('translatePanel').hidden);
$('translateClose').onclick=()=>{setTranslatorOpen(false);$('translateToggle').focus()};
document.addEventListener('pointerdown',ev=>{const panel=$('translatePanel');if(!panel.hidden&&!panel.contains(ev.target)&&!$('translateToggle').contains(ev.target))setTranslatorOpen(false)});
document.addEventListener('keydown',ev=>{if(ev.key==='Escape'&&!$('translatePanel').hidden){setTranslatorOpen(false);$('translateToggle').focus()}});
function translatorInputChanged(){translationStatusMessage='';$('translationResultWrap').hidden=true;syncTranslator()}
$('translateText').addEventListener('input',translatorInputChanged);
$('translateContext').addEventListener('input',translatorInputChanged);
$('translateText').addEventListener('keydown',ev=>{if(ev.key==='Enter'&&(ev.ctrlKey||ev.metaKey)){ev.preventDefault();runOfflineTranslation()}});
$('translateContext').addEventListener('keydown',ev=>{if(ev.key==='Enter'&&(ev.ctrlKey||ev.metaKey)){ev.preventDefault();runOfflineTranslation()}});
$('translateClear').onclick=()=>{translationStatusMessage='';$('translateText').value='';$('translateContext').value='';$('translationResultWrap').hidden=true;syncTranslator();$('translateText').focus()};
$('translateButton').onclick=runOfflineTranslation;
$('copyTranslation').onclick=async()=>{const text=$('translateResult').textContent;if(!text)return;try{await copyText(text);$('copyTranslation').textContent='Скопировано ✓';setTimeout(()=>{if($('copyTranslation').isConnected)$('copyTranslation').textContent='Копировать'},1400)}catch{note('Не удалось скопировать перевод.')}};
async function runOfflineTranslation(){const text=$('translateText').value.trim(),context=$('translateContext').value.trim();if(!text||busy||submitting||translationBusy||uploadingFiles||!modelReady)return;translationStatusMessage='';setTranslationBusy(true);$('translationResultWrap').hidden=true;let error='';try{const result=await api('/api/translate',{method:'POST',body:JSON.stringify({text,context})});$('translateResult').textContent=String(result.translation||'');$('translationResultWrap').hidden=!$('translateResult').textContent}catch(e){error=e.message}finally{translationStatusMessage=error?`Ошибка: ${error}`:(!$('translationResultWrap').hidden?'Готово · переведено локальной моделью.':'Локальная модель не вернула перевод.');setTranslationBusy(false)}}
async function refreshState(){try{render(await api('/api/state'));return true}catch(e){$('statusText').textContent='ошибка связи';note(e.message);return false}}
async function loadSession(id){if(busy||submitting||uploadingFiles||voiceRequestBusy||voiceRecording||voiceStopping||selectedAttachments.length){if(selectedAttachments.length)note('Сначала отправь файлы из очереди или убери их из неё, затем переключай чат.');return}try{render(await api('/api/load',{method:'POST',body:JSON.stringify({id})}));pending=null}catch(e){note(e.message)}}
$('newChat').onclick=async()=>{if(busy||submitting||uploadingFiles||voiceRequestBusy||voiceRecording||voiceStopping||selectedAttachments.length){if(selectedAttachments.length)note('Сначала отправь файлы из очереди или убери их из неё, затем создавай новый чат.');return}try{render(await api('/api/new',{method:'POST',body:'{}'}));$('prompt').focus()}catch(e){note(e.message)}};
function setUploadingFiles(value){uploadingFiles=!!value;syncComposer();updateFileHint()}
async function uploadAndStageFiles(fileList){
  const files=Array.from(fileList||[]).filter(file=>file&&typeof file.name==='string'&&typeof file.size==='number');
  if(!files.length){note('Не удалось получить файлы из перетаскивания.');return}
  if(files.length>MAX_UPLOAD_FILES){note(`За раз можно загрузить не более ${MAX_UPLOAD_FILES} файлов.`);return}
  const tooLarge=files.find(file=>file.size>MAX_UPLOAD_FILE_BYTES);
  if(tooLarge){note(`Файл «${tooLarge.name}» больше лимита 25 МБ.`);return}
  const total=files.reduce((sum,file)=>sum+file.size,0);
  if(total>MAX_UPLOAD_BATCH_BYTES){note('Общий размер одной загрузки не должен превышать 100 МБ.');return}
  if(uploadingFiles||busy||submitting||translationBusy||voiceRequestBusy||voiceRecording||voiceStopping){note('Дождись завершения текущего действия перед загрузкой файлов.');return}
  if(!state){const loaded=await refreshState();if(!loaded||!state)return}
  setUploadingFiles(true);
  try{
    const form=new FormData();files.forEach(file=>form.append('files',file,file.name));
    const result=await api('/api/upload',{method:'POST',body:form});
    const saved=Array.isArray(result.files)?result.files:[],failed=Array.isArray(result.failed)?result.failed:[];
    let staged=0,queued=0,missingPaths=0;const detectedImages=saved.filter(item=>item.mime_type).length;
    for(const record of saved){
      if(!record||typeof record!=='object')continue;
      const file=files[Number(record.index)];if(!file)continue;
      const fullPath=typeof record.full_path==='string'?record.full_path:'';
      if(!fullPath){missingPaths++;continue}
      const name=String(record.actual_name||record.stored_name||record.name||file.name);
      const item={file,name,full_path:fullPath,size:file.size,mime_type:String(record.mime_type||''),url:''};
      uploadedFileObjects.set(fullPath,file);selectedAttachments.push(item);queued++;
      if(item.mime_type&&state?.allow_images!==false){
        const selectedBytes=selectedImages.reduce((sum,current)=>sum+(Number(current.file?.size)||0),0);
        if(file.size<=MAX_CHAT_IMAGE_BYTES&&selectedImages.length<MAX_CHAT_IMAGES&&selectedBytes+file.size<=MAX_CHAT_IMAGES_TOTAL_BYTES){
          try{item.url=URL.createObjectURL(file);selectedImages.push(item);staged++}catch{}
        }
      }
    }
    if(state){
      const existing=Array.isArray(state.uploaded_files)?state.uploaded_files.slice():[],known=new Set(existing.map(item=>String(item?.full_path||'')));
      for(const record of saved){if(!record?.full_path||known.has(String(record.full_path)))continue;existing.push({name:String(record.actual_name||record.stored_name||record.name||''),full_path:String(record.full_path),relative_path:String(record.relative_path||record.stored_name||''),size:Number(record.size)||0,mime_type:record.mime_type||null});known.add(String(record.full_path))}
      state.uploaded_files=existing
    }
    renderSelectedImages();renderSavedFiles();
    await refreshState();
    updateFileHint();
    let message=`Сохранено в рабочей папке: ${saved.length} из ${files.length} файлов.`;
    if(queued)message+=` В очередь добавлено: ${queued}. Полные пути ко всем сохранённым файлам показаны ниже.`;
    if(result.session_metadata_saved===false)message+=' Не удалось сохранить список файлов в истории чата; скопируй показанные пути, если они понадобятся после закрытия страницы.';
    if(state?.allow_images===false&&detectedImages)message+=` Фото сохранены и попадут в очередь по путям; в режиме Animagine их байты модели не отправляются.`;
    else if(staged)message+=` Фото для vision готовы к отправке: ${staged}.`;
    if(missingPaths)message+=` Для ${missingPaths} файлов сервер не вернул полный путь, они не добавлены в очередь.`;
    if(state?.allow_images!==false&&detectedImages>staged)message+=` ${detectedImages-staged} фото будут переданы только по путям, не как изображения (проверь лимит 10 шт., 12 МБ на фото и 40 МБ суммарно).`;
    if(failed.length)message+=` Не удалось сохранить: ${failed.map(item=>item.name||'файл').join(', ')}.`;
    note(message)
  }catch(error){note(error.message||'Не удалось сохранить файлы в папку чата.');await refreshState()}
  finally{setUploadingFiles(false)}
}
$('attachBtn').onclick=()=> $('imageFile').click();
$('imageFile').onchange=()=>{const files=Array.from($('imageFile').files||[]);$('imageFile').value='';void uploadAndStageFiles(files)};
let fileDragDepth=0;
function hasFileDrag(event){const transfer=event?.dataTransfer;if(!transfer)return false;return Array.from(transfer.types||[]).includes('Files')||!!transfer.files?.length}
function setDropOverlay(show){$('dropOverlay').classList.toggle('open',!!show);$('dropOverlay').setAttribute('aria-hidden',String(!show))}
window.addEventListener('dragenter',event=>{if(!hasFileDrag(event))return;event.preventDefault();fileDragDepth++;setDropOverlay(true)});
window.addEventListener('dragover',event=>{if(!hasFileDrag(event))return;event.preventDefault();if(event.dataTransfer)event.dataTransfer.dropEffect='copy';setDropOverlay(true)});
window.addEventListener('dragleave',event=>{if(!hasFileDrag(event))return;fileDragDepth=Math.max(0,fileDragDepth-1);if(fileDragDepth===0||event.relatedTarget===null)setDropOverlay(false)});
window.addEventListener('drop',event=>{
  if(!hasFileDrag(event))return;
  event.preventDefault();fileDragDepth=0;setDropOverlay(false);
  const files=Array.from(event.dataTransfer?.files||[]);
  if(files.length)void uploadAndStageFiles(files);else note('Перетащи отдельные файлы; загрузка папок не поддерживается.')
});
$('compose').onsubmit=async ev=>{
  ev.preventDefault();
  if(busy||submitting||translationBusy||uploadingFiles||voiceRequestBusy||voiceRecording||voiceStopping)return;
  if(!modelReady){note('Дождись, пока KoboldCpp загрузит модель и станет готовым.');return}
  const text=$('prompt').value.trim(),queuedAttachments=selectedAttachments.slice(),imageAttachments=selectedImages.filter(item=>queuedAttachments.includes(item)&&item.file);
  if(!text&&!queuedAttachments.length)return;
  if(imageAttachments.length>MAX_CHAT_IMAGES){note(`Можно отправить не более ${MAX_CHAT_IMAGES} фотографий за раз.`);return}
  const totalImageBytes=imageAttachments.reduce((sum,item)=>sum+(Number(item.file?.size)||0),0);
  if(imageAttachments.some(item=>item.file.size>MAX_CHAT_IMAGE_BYTES)||totalImageBytes>MAX_CHAT_IMAGES_TOTAL_BYTES){note('Проверь лимиты изображений: до 12 МБ каждое и до 40 МБ суммарно.');return}
  setSubmitting(true);let previewCandidate=null;
  try{
    if(!state){const loaded=await refreshState();if(!loaded||!state)return}
    if(busy)return;
    const baselineCount=Array.isArray(state.messages)?state.messages.length:0;if(voiceAutoSpeakAfterTurn){voiceAutoSpeakBaselineCount=baselineCount;voiceAutoSpeakSessionId=String(state.session_id||'')}
    const effectiveText=text||(imageAttachments.length===1?'Что на этой фотографии? Опиши подробно.':imageAttachments.length>1?'Посмотри все приложенные фотографии. Опиши каждую и сравни их.':'Рассмотри приложенные файлы по указанным путям и сообщи, что в них.');
    const attachmentMetadata=queuedAttachments.map(item=>({name:item.name,full_path:item.full_path}));
    const images=[];
    for(const item of imageAttachments){
      const dataUrl=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result));reader.onerror=reject;reader.readAsDataURL(item.file)});
      const comma=dataUrl.indexOf(',');if(comma<0)throw new Error(`Не удалось прочитать фотографию «${item.name}».`);
      images.push({name:item.name,full_path:item.full_path,type:item.mime_type,data:dataUrl.slice(comma+1)})
    }
    if(imageAttachments.length)previewCandidate=queueImagePreview(messageTextWithAttachments(effectiveText,attachmentMetadata),imageAttachments.map(item=>item.url),baselineCount);
    pending=createPendingTurn();
    const res=await api('/api/send',{method:'POST',body:JSON.stringify({text:effectiveText,images,attachments:attachmentMetadata})});
    if(previewCandidate&&res.session_id)previewCandidate.sessionId=String(res.session_id);
    $('prompt').value='';if(queuedAttachments.length)clearAttachmentQueue({keepUrls:true,updateHint:false});
    $('fileHint').textContent='Генерация запущена…';setBusy(true);await refreshState();renderPending()
  }catch(error){
    if(voiceAutoSpeakAfterTurn){voiceAutoSpeakAfterTurn=false;voiceAutoSpeakSessionId='';setVoiceStatus('Распознанный запрос не удалось отправить в чат.',true)}
    pending=null;note(error.message);await refreshState();
    if(previewCandidate){if(previewCandidate.bound)clearAttachmentQueue({keepUrls:true,updateHint:false});else discardQueuedImagePreview(previewCandidate)}
  }finally{setSubmitting(false)}
};
$('prompt').onkeydown=ev=>{if(ev.key==='Enter'&&!ev.shiftKey){ev.preventDefault();$('compose').requestSubmit()}};
$('stopBtn').onclick=async()=>{try{await api('/api/stop',{method:'POST',body:'{}'});$('statusLine').textContent='Останавливаю…'}catch(e){note(e.message)}};
$('exitBtn').onclick=async()=>{if(!confirm('Остановить только веб-чат? Серверы моделей останутся работать.'))return;try{await api('/api/shutdown',{method:'POST',body:'{}'});$('statusText').textContent='веб-чат закрывается'}catch(e){note(e.message)}};
async function refreshLogs(){const port=$('logPort').value;try{const box=$('serverLogs'),d=await api('/api/logs?port='+port),wasNearBottom=!logsLoaded||(box.scrollTop+box.clientHeight>=box.scrollHeight-40),oldScroll=box.scrollTop,selectionSnapshot=selectionWithin(box)?captureSelectionIn(box):null,next=d.text||'(логов пока нет)',info=d.exists?`обновлено ${d.updated} · порт ${port}${d.truncated?' · показан хвост 512 КБ':''}`:`нет захваченного лога для ${port}`;$('logInfo').textContent=info;if((box.textContent||'')!==next){box.textContent=next;if(selectionSnapshot){box.scrollTop=oldScroll;restoreSelectionIn(box,selectionSnapshot)}}if(!selectionSnapshot){if(wasNearBottom)box.scrollTop=box.scrollHeight;else box.scrollTop=oldScroll}logsLoaded=true}catch(e){$('logInfo').textContent=e.message}}
$('refreshLogs').onclick=()=>{logsLoaded=false;refreshLogs()};$('logPort').onchange=()=>{logsLoaded=false;refreshLogs()};setInterval(refreshLogs,2500);
function closePermission(id){if(!permissionId||String(permissionId)!==String(id))return false;permissionId=null;if(permissionDeadlineTimer)clearInterval(permissionDeadlineTimer);permissionDeadlineTimer=null;$('permissionOverlay').classList.remove('open');return true}
function showPermission(ev){permissionId=String(ev.id||'');if(!permissionId)return;if(permissionDeadlineTimer)clearInterval(permissionDeadlineTimer);$('permissionWhy').textContent=ev.why||'';$('permissionCommand').textContent=ev.command||'';const a=ev.analysis||{};const risky=['delete','danger'].includes(a.klass);const names={read:'чтение',write:'запись',net:'скачивание или сеть',exec:'запуск кода',delete:'удаление',danger:'опасная команда',command:'команда'};const once=a.external_once?'РАЗОВОЕ подтверждение — сохранить разрешение нельзя. ':'';const targets=(a.external_targets||[]).length?' · цели: '+a.external_targets.join(', '):'';$('permissionAnalysis').textContent=`${once}Класс: ${names[a.klass]||a.klass||'команда'} · ${a.parts||''}${targets} ${(a.sensitive||[]).length?'· чувствительные: '+a.sensitive.join(', '):''} ${(a.danger||[]).length?'· опасные признаки: '+a.danger.join('; '):''}`;document.querySelector('[data-choice="a"]').textContent=risky?'Всегда для класса (рискованно)':'Всегда для класса';const choices=ev.choices||[];document.querySelectorAll('[data-choice]').forEach(btn=>{btn.hidden=!choices.includes(btn.dataset.choice);btn.disabled=false});const expires=Number(ev.expires_at_ms)||Date.now()+Number(ev.timeout_seconds||1800)*1000;function updateDeadline(){const left=Math.max(0,Math.ceil((expires-Date.now())/1000)),m=Math.floor(left/60),s=String(left%60).padStart(2,'0');$('permissionDeadline').textContent=left?`Осталось ${m}:${s}. Если не ответить, команда не выполнится.`:'Время истекло; ожидание ответа сервера…'}updateDeadline();permissionDeadlineTimer=setInterval(updateDeadline,1000);$('permissionOverlay').classList.add('open');$('statusLine').textContent='Ожидание подтверждения…'}
document.querySelectorAll('[data-choice]').forEach(btn=>btn.onclick=async()=>{if(!permissionId)return;const id=permissionId;document.querySelectorAll('[data-choice]').forEach(b=>b.disabled=true);try{await api('/api/permission',{method:'POST',body:JSON.stringify({id,choice:btn.dataset.choice})});closePermission(id)}catch(e){if(permissionId===id){if(e.status===409)closePermission(id);note(e.message)}}finally{if(permissionId===id)document.querySelectorAll('[data-choice]').forEach(b=>b.disabled=false)}});
refreshModelReadiness();setInterval(refreshModelReadiness,1500);refreshVoiceCapabilities(true);setInterval(()=>refreshVoiceCapabilities(true),15000);
const source=new EventSource('/api/events');source.onopen=()=>{$('statusText').textContent=modelReady?'подключено':'ожидание модели…';refreshState();refreshModelReadiness();refreshVoiceCapabilities(true)};source.onerror=()=>{$('statusText').textContent='переподключаюсь…'};
source.onmessage=async ev=>{let e;try{e=JSON.parse(ev.data)}catch{return}switch(e.type){
 case 'turn_start': pending=createPendingTurn();setBusy(true);$('statusLine').textContent='Отправлено модели…';await refreshState();renderPending();break;
 case 'assistant_delta': if(!pending)pending=createPendingTurn();pending.content+=e.text||'';updatePendingContent();break;
 case 'reasoning_delta': if(!pending)pending=createPendingTurn();{const delta=String(e.text||'');if(delta){pending.reasoning=(pending.reasoning+delta).slice(-24000);let thought=pending.currentThought,created=false;if(!thought){const startedAt=Number(pending.phaseStartedAt)||Date.now();thought={kind:'thought',id:`live-thought-${++pending.activityCounter}`,text:'',startedAt,elapsed:0,status:'running'};pending.currentThought=thought;pending.activity.push(thought);pending.phaseStartedAt=null;created=true}thought.text=(String(thought.text||'')+delta).slice(-24000);thought.elapsed=Math.max(0,(Date.now()-(thought.startedAt||Date.now()))/1000);if(created)renderPending();else updatePendingThought()}}break;
 case 'reasoning_full': if(!pending)pending=createPendingTurn();{const full=String(e.text||''),current=pending.reasoning||'',currentTrim=current.trim(),fullTrim=full.trim();if(full){if(!current||full.startsWith(current)||fullTrim.startsWith(currentTrim))pending.reasoning=full.slice(-24000);else if(!(current.replace(/\s+$/,'').endsWith(fullTrim)||current.endsWith(full)))pending.reasoning=(current+'\n\n--- следующий ответ модели ---\n\n'+full).slice(-24000);mergePendingThought(full)}}break;
 case 'tool_start': if(!pending)pending=createPendingTurn();closePendingThought();pending.phaseStartedAt=null;{const tool={id:String(e.id||`live-tool-${pending.tools.length+1}`),name:e.name,args:e.args,status:'running',result:'',streamText:'',elapsed:null};pending.tools.push(tool);pending.activity.push({kind:'tool',tool_id:tool.id})}renderPending();break;
 case 'file_changes': if(pending){const t=pending.tools.find(x=>String(x.id)===String(e.id));if(t){t.fileChanges=Array.isArray(e.files)?e.files:[];renderPending()}}break;
 case 'tool_end': if(pending){const t=pending.tools.find(x=>String(x.id)===String(e.id));if(t){t.status=e.status||'done';t.result=String(e.result||'').slice(0,24000);t.elapsed=validSeconds(e.elapsed)}pending.currentThought=null;pending.phaseStartedAt=Date.now();renderPending()}break;
 case 'command_line': if(pending&&pending.tools.length){const t=pending.tools[pending.tools.length-1];t.streamText=(String(t.streamText||'')+String(e.text||'')+'\n').slice(-24000);updatePendingTool(t)}break;
 case 'progress': $('statusLine').textContent=e.text||'Модель отвечает…';break;
 case 'revision_start': if(pending){closePendingThought();pending.phaseStartedAt=Date.now();pending.content='';renderPending()}$('statusLine').textContent='Основная модель делает одну попытку исправления…';break;
 case 'review_status': $('statusLine').textContent=e.status==='started'?'Проверяющая анализирует ответ…':'Проверка завершена';break;
 case 'review_result': if(!pending)pending=createPendingTurn();pending.review=e.verdict==='ok'?'явных проблем не найдено · без гарантии':e.verdict==='revise'?'вероятная проблема обнаружена':e.verdict==='uncertain'?'не удалось уверенно оценить':e.state==='error'?'проверка не выполнена':e.state==='cancel'?'остановлена':'неизвестно';renderPending();break;
 case 'permission_request': showPermission(e);break;
 case 'permission_closed': if(closePermission(e.id)&&e.reason==='timed_out'){note('Пользователь не ответил за 30 минут. Команда не выполнена.');$('statusLine').textContent='Время подтверждения истекло; агент продолжает…'}break;
 case 'turn_done': pending=null;if(permissionId)closePermission(permissionId);setBusy(false);updateFileHint();$('statusLine').textContent=e.message||'Готово';await refreshState();if(voiceAutoSpeakAfterTurn){voiceAutoSpeakAfterTurn=false;await autoSpeakVoiceAnswer()}break;
 case 'model_error': note(e.error||'Ошибка модели');$('statusLine').textContent='Ошибка модели';break;
 case 'turn_error': pending=null;setBusy(false);updateFileHint();if(voiceAutoSpeakAfterTurn){voiceAutoSpeakAfterTurn=false;voiceAutoSpeakSessionId='';setVoiceStatus('Модель не смогла ответить на голосовой запрос; озвучивать нечего.',true)}note(e.error||'Ошибка ответа');$('statusLine').textContent='Ошибка';await refreshState();break;
 case 'notice': note(e.text||'');break;
 case 'shutdown': $('statusText').textContent='веб-чат остановлен';break;
 }};
refreshState();refreshLogs();
