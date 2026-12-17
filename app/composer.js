'use strict';
// The textarea owns text selection, IME, navigation and native clipboard shortcuts.
// Keep history local to the active draft, including edits made by the application.
window.DraftControls=(()=>{
 let undo=[],redo=[],before,last,group,recall;
 let prediction,suggestion='',dismissed='',slash,selected=-1,commands=[];
 const snapshot=()=>({text:draft.value,start:draft.selectionStart,end:draft.selectionEnd,direction:draft.selectionDirection});
 function reset(){
  undo=[];redo=[];recall=before=group=null;last=snapshot();
  hideCommands()
 }
 function remember(old,type=''){
  const current=snapshot();
  last=current;before=null;
  if(!old||old.text===current.text)return;
  // Group adjacent keystrokes, but keep a paste, a replacement or a recall atomic.
  const now=performance.now();
  const join=/^(insertText|insertCompositionText|deleteContentBackward|deleteContentForward)$/.test(type)
   &&type===group?.type&&now-group.time<1100&&old.text===group.text
   &&(type==='insertCompositionText'||old.start===old.end&&old.start===group.end);
  if(!join){
   undo.push(old);
   if(undo.length>80)undo.shift()
  }
  group={type,time:now,text:current.text,end:current.end};redo=[];recall=null
 }
 function show({text,start=text.length,end=start,direction='none'}){
  draft.value=text;
  draft.setSelectionRange(start,end,direction);
  last=snapshot();before=group=null;
  hideCommands();fit();
  if(end===text.length)draft.scrollTop=draft.scrollHeight;
  else if(!start)draft.scrollTop=0
 }
 function replace(value){
  const old=snapshot();
  show(typeof value==='string'?{text:value}:value);
  remember(old)
 }
 function stepHistory(forward){
  const stack=forward?redo:undo;
  if(!stack.length)return;
  (forward?undo:redo).push(snapshot());recall=null;show(stack.pop())
 }
 function historyKey(back){
  const pos=draft.selectionStart;
  if(pos!==draft.selectionEnd)return false;
  if(back&&pos!==0){
   // A second Up after recall continues through single-line prompts. Keep
   // ordinary cursor movement inside multiline (including wrapped) text.
   if(!recall||pos!==draft.value.length||draft.scrollHeight>40)return false
  }
  if(!back&&(!recall||pos!==draft.value.length))return false;
  const state=recall||{saved:snapshot(),index:-1,prompts:(chat?.messages||[])
   .filter(m=>m.role==='user'&&m.content?.trim()).map(m=>m.content).reverse()};
  if(!state.prompts.length)return false;
  const index=state.index+(back?1:-1);
  if(index>=state.prompts.length)return true;
  replace(index<0?state.saved:state.prompts[index]);
  if(index>=0){state.index=index;recall=state}
  return true
 }
 function paste(e){
  const data=e.clipboardData;
  if(!data)return;
  const items=Array.from(data.files||[]);
  if(!items.length)for(const item of data.items||[]){
   const file=item.kind==='file'&&item.getAsFile();
   if(file)items.push(file)
  }
  if(items.length){e.preventDefault();upload(items);return}
  // Some desktop surfaces send paste to the document, others to the textarea.
  // Read only what this user-initiated event provides, never the clipboard API.
  const text=data.getData?.('text/plain');
  if(text){e.preventDefault();insert(text.replace(/\r\n?/g,'\n'))}
 }
 function update(){
  if(!prediction)return;
  const reply=chat?.messages?.at(-1);
  const text=reply?.trace?.suggestion;
  const allowed=reply?.role==='assistant'&&typeof text==='string'&&S.preferences?.predictions!==false
   &&reply.id!==dismissed&&!isMissing&&!draft.value&&!files.length&&!sources&&!picture&&!videoShape
   &&!job&&!chat.running&&!recorder&&!voicePending&&!uploadsInFlight&&!manualReview&&!mediaReview&&!permissionReview;
  suggestion=allowed?text.trim():'';
  prediction.hidden=!suggestion;
  if(!suggestion){draft.removeAttribute('aria-describedby');return}
  draft.placeholder='';
  draft.setAttribute('aria-describedby',prediction.id);
  prediction.firstChild.textContent=suggestion;
  const accept=prediction.lastChild;
  accept.textContent=S.desktop?'Tab':'Use';
  accept.title=suggestion;accept.setAttribute('aria-label','Use suggested prompt · '+suggestion)
 }
 function acceptPrediction(){
  if(!suggestion||draft.value)return;
  dismissed=chat.messages.at(-1).id;
  replace(suggestion);draft.focus()
 }
 function options(){
  const enabled=input();enabled.type='checkbox';enabled.id='showPredictions';
  enabled.checked=S.preferences.predictions!==false;
  enabled.onchange=async()=>{
   enabled.disabled=true;
   try{await setPrefs({predictions:enabled.checked})}
   finally{enabled.checked=S.preferences.predictions!==false;enabled.disabled=false}
  };
  const label=el('label','line');label.append(enabled,'Show predictions');
  return [label,small('Suggest a follow-up when a reply is ready. Press Tab, use Space on mobile, or tap the suggestion button to edit it before sending.'),
   box('stack',button('Keyboard shortcuts',help,'row'),button('Command menu',palette,'row'))]
 }
 function focusDraft(){
  hideNav();if(panelCoversChat())closeInfo(false);
  draft.focus()
 }
 function toggleSidebar(){
  const opened=narrow()?document.body.classList.contains('open'):!document.body.classList.contains('collapsed');
  $(opened?'collapse':'expand').click()
 }
 function newChat(){if(panelCoversChat())closeInfo(false);fresh()}
 function searchChats(){$('expand').click();$('query').focus();$('query').select()}
 function changeChat(direction,attention=false){
  const list=results.chats||[],current=list.findIndex(x=>x.id===chat?.id);
  if(!list.length)return;
  for(let n=1;n<=list.length;n++){
   const item=list[((current<0?(direction<0?0:-1):current)+direction*n+list.length)%list.length];
   if(!attention||item.unread){openChat(item.id);return}
  }
  notify('No unread chats')
 }
 function projectPicker(){
  const list=[['No project','',()=>scope('')],['New project','',()=>editProject()],
   ...(S.projects||[]).map(item=>[item.name,'',()=>scope(item.id)])];
  chooser('Choose project','Search projects',q=>list.filter(([name])=>name.toLowerCase().includes(q)))
 }
 function chooseEffort(){
  const options=box('stack');
  for(const [key,name] of [['off','Off'],['low','Low'],['high','High']]){
   const active=(S.preferences.effort||'high')===key;
   const option=button(name,async()=>{
    if(!active)await setPrefs({effort:key});
    close();focusDraft()
   },'row',active?'check':'');
   option.setAttribute('aria-pressed',String(active));options.append(option)
  }
  dialog('Reasoning effort',options,small('Applies to future replies using this model.'))
 }
 function archive(){
  const item=chat,archived=!item.archived;
  return post('edit',{id:item.id,archived}).then(async()=>{
   item.archived=archived;await sidebar();repaintPanel();notify(archived?'Chat archived':'Chat restored')
  })
 }
 function copyLast(code=false){
  if(code){
   const blocks=$('messages').querySelectorAll('article.turn:not(.user) pre code');
   const block=blocks[blocks.length-1];
   if(block)return copyText(block.textContent)
  }else{
   const reply=chat?.messages?.findLast(m=>m.role==='assistant'&&m.content);
   if(reply)return copyText(reply.content)
  }
  notify(code?'No code block to copy':'No reply to copy')
 }
 // Keep the command menu, slash completions and keyboard reference in sync.
 function actions(){
  const list=[
   ['New chat','Ctrl+N, Ctrl+Shift+O',newChat,'new'],
   ['Search chats','Ctrl+Shift+K',searchChats,'chat'],
   ['Focus composer','Shift+Esc',focusDraft],
   ['Keyboard shortcuts','Ctrl+/',help,'help'],
   ['Settings','Ctrl+,',()=>settings(),'settings'],
   ['Composer settings','',()=>settings('Composer'),'composer'],
   ['Toggle sidebar','Ctrl+B, Ctrl+Shift+S',toggleSidebar],
   ['Attach files','Ctrl+O',()=>mediaChoices()[0].click(),'attach'],
   ['Search local files','Ctrl+P',()=>library(!!project),'files'],
   ['Choose model','Alt+M',modelPanel,'model'],
   ['Tools and skills','',toolPanel,'tools'],
   ['Research the web','',webPanel,'search'],
   ['Saved memories','',()=>settings('Memory'),'memories'],
   ['Dictate','Ctrl+Shift+D',()=>$('mic').click(),'dictate'],
   ['Creations','',creations,'creations'],
   ['Choose project','Ctrl+Alt+Shift+O',projectPicker,'project'],
   ['New standalone chat','Ctrl+Alt+O',()=>scope('')]
  ];
  if(['qwen4','iq4'].includes(engine.selected))list.push(['Reasoning effort','Ctrl+Shift+M',chooseEffort,'reasoning']);
  if(S.desktop)list.push(['Take screenshot','',takeScreenshot,'screenshot'],['Desktop access','',()=>settings('Desktop'),'permissions']);
  if(S.desktop&&window.LocalExtensions){
   list.push(['Local MCP connectors','',()=>LocalExtensions.open('mcp'),'mcp']);
   if(S.preferences?.web!=='off')list.push(['Read a public page','',()=>LocalExtensions.open('browse'),'browse'])
  }
  if($('statsButton'))list.push(['Model statistics','',()=>$('statsButton').click(),'status']);
  if(chat)list.unshift(
   ['Find in this chat','Ctrl+F',findInChat,'find'],
   [chat.pinned?'Unpin chat':'Pin chat','Ctrl+Alt+P',()=>setPin(chat),'pin'],
   [chat.archived?'Restore chat':'Archive chat','Ctrl+Shift+A',archive,'archive'],
   ['Rename chat','Ctrl+Alt+R',()=>editChat(),'rename'],
   ['Toggle activity','Ctrl+Alt+U',()=>!$('chatInfo').hidden&&infoTab==='activity'?closeInfo():openInfo('activity'),'activity'],
   ['Copy last response','Ctrl+Shift+C',()=>copyLast()],
   ['Copy last code block','Ctrl+Shift+;',()=>copyLast(true)]
  );
  return list
 }
 const keys=[
  ['Send','Enter'],['New line','Shift+Enter'],['Send as text','Ctrl+Enter'],
  ['Previous prompt at start','↑'],['Next prompt or restore draft at end','↓'],
  ['Accept a prediction','Tab'],['Dismiss, cancel or stop','Esc'],
  ['Select all, cut, copy, paste','Ctrl+A / X / C / V'],['Undo','Ctrl+Z'],['Redo','Ctrl+Y, Ctrl+Shift+Z'],
  ['Approve focused request','Enter on Allow'],['Decline request','Esc'],
  ['Image viewer · zoom','+ / −'],['Image viewer · fit or actual size','0 / 1'],
  ['Image viewer · previous or next','Page Up / Page Down'],['Select an image area','E'],
  ['Command menu','Ctrl+K, Ctrl+Shift+P'],['Slash commands','/'],
  ['Next chat','Ctrl+Tab, Ctrl+PageDown, Ctrl+Shift+]'],
  ['Previous chat','Ctrl+Shift+Tab, Ctrl+PageUp, Ctrl+Shift+['],
  ['Open chat by position','Ctrl+1–9'],['Next unread chat','Ctrl+Alt+A'],
  ['Next match','Ctrl+G, F3'],['Previous match','Ctrl+Shift+G, Shift+F3']
 ];
 function help(){
  const rows=box('shortcut-list');
  const windowKeys=S.desktop?[
   ['Zoom in or out','Ctrl++ / Ctrl+−'],['Reset zoom','Ctrl+0'],['Full screen','F11'],['Close window','Ctrl+W']
  ]:[];
  for(const [name,key] of [...keys,...actions(),...windowKeys]){
   if(key)rows.append(box('shortcut-item',el('span','',name),el('kbd','',key)))
  }
  dialog('Keyboard shortcuts',rows)
 }
 function chooser(title,placeholder,items,initial=''){
  const q=input(initial,placeholder),out=box('stack command-list');
  q.type='search';q.setAttribute('aria-label',placeholder);
  let index=0;
  function select(index){
   const active=out.querySelector('button.selected');active?.classList.remove('selected');
   const row=out.querySelectorAll('button')[index];row?.classList.add('selected');
   row?.scrollIntoView({block:'nearest'})
  }
  function fill(){
   out.replaceChildren();
   for(const [name,hotkey,run,command] of items(q.value.trim().toLowerCase())){
    const row=button('',()=>{close();run()},'row');
    row.append(el('span','ellipsis',name));
    if(command)row.append(small('/'+command));
    if(hotkey)row.append(el('kbd','',hotkey));
    out.append(row)
   }
   if(!out.children.length)out.append(small('No matches'));
   index=0;select(index)
  }
  q.oninput=fill;
  q.onkeydown=e=>{
   if(e.isComposing)return;
   const count=out.querySelectorAll('button').length;
   if(e.key==='Enter'){e.preventDefault();out.querySelector('button.selected')?.click()}
   if(count&&['ArrowDown','ArrowUp'].includes(e.key)){
    e.preventDefault();index=(index+count+(e.key==='ArrowDown'?1:-1))%count;select(index)
   }
  };
  dialog(title,q,out);fill();q.focus();q.select()
 }
 function palette(){
  const list=actions();
  chooser('Commands','Search commands or chats',q=>{
   const matches=list.filter(([name,key,,command])=>(name+' '+key+' '+(command?'/'+command:'')).toLowerCase().includes(q));
   const chats=(results.chats||[]).filter(item=>item.title?.toLowerCase().includes(q)).slice(0,20);
   return [...matches,...chats.map(item=>[item.title,'',()=>openChat(item.id)])]
  })
 }
 let find=null;
 function findInChat(){
  if(!chat){searchChats();return}
  chooser('Find in this chat','Search messages',q=>{
   const matches=[];
   for(const m of chat.messages){
    const text=m.content||'',at=text.toLowerCase().indexOf(q);
    if(at>=0)matches.push([compactText(text.slice(Math.max(0,at-28))),m.role==='user'?'You':'Hurghada',()=>{
     find={key:composerKey,q,ids:matches.map(x=>x[4]),index:matches.findIndex(x=>x[4]===m.id)};
     goToTurn(m.id)
    },'',m.id])
   }
   return matches
  },find?.key===composerKey?find.q:'')
 }
 function findNext(delta){
  if(!find||find.key!==composerKey)return findInChat();
  find.index=(find.index+find.ids.length+delta)%find.ids.length;
  goToTurn(find.ids[find.index])
 }
 function hideCommands(){
  commands=[];selected=-1;
  if(slash){slash.hidden=true;slash.replaceChildren();draft.removeAttribute('aria-activedescendant')}
 }
 function highlightCommand(){
  [...slash.children].forEach((row,i)=>{
   row.classList.toggle('selected',i===selected);
   row.setAttribute('aria-selected',String(i===selected))
  });
  const row=slash.children[selected];
  if(row){draft.setAttribute('aria-activedescendant',row.id);row.scrollIntoView({block:'nearest'})}
 }
 function runCommand(index){
  const cmd=commands[index];
  if(!cmd)return;
  replace('');cmd[2]()
 }
 function suggestCommands(){
  hideCommands();
  // Only short command names qualify. Paths, links and pasted text stay literal.
  if(!/^\/[a-z]*$/i.test(draft.value)||job||manualReview||recorder)return;
  const prefix=draft.value.slice(1).toLowerCase();
  commands=actions().filter(([, , ,name])=>name?.startsWith(prefix));
  if(!commands.length)return;
  commands.forEach(([label,,,name],i)=>{
   const row=button('/'+name,()=>runCommand(i),'row');row.tabIndex=-1;
   row.id='command-'+name;row.setAttribute('role','option');row.append(small(label));slash.append(row)
  });
  selected=0;slash.hidden=false;highlightCommand()
 }
 function commandKey(e){
  if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return false;
  if(e.key==='Escape'){hideCommands();return true}
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
   selected=(selected+commands.length+(e.key==='ArrowUp'?-1:1))%commands.length;
   highlightCommand();return true
  }
  if(e.key==='Tab'){
   const completed='/'+commands[selected][3];
   if(draft.value===completed){hideCommands();return false}
   replace(completed);suggestCommands();return true
  }
  if(e.key==='Enter'){
   if(draft.value.length>1&&commands[selected][3]===draft.value.slice(1).toLowerCase())runCommand(selected);
   else{replace('/'+commands[selected][3]);suggestCommands()}
   return true
  }
  return false
 }
 const editing=n=>n?.matches?.('input,textarea,select')||n?.isContentEditable;
 const composing=e=>e.isComposing||e.keyCode===229;
 function onKey(e){
  if(composing(e)||e.defaultPrevented||modal.open)return;
  const ctrl=e.ctrlKey||e.metaKey,key=e.key.toLowerCase(),plain=!ctrl&&!e.altKey&&!e.shiftKey;
  if(ctrl&&!e.altKey&&(key==='z'||key==='y')){
   e.preventDefault();stepHistory(key==='y'||e.shiftKey);return
  }
  if(!slash.hidden&&commandKey(e)){e.preventDefault();return}
  if(plain&&(key==='arrowup'||key==='arrowdown')&&historyKey(key==='arrowup')){e.preventDefault();return}
  if(plain&&suggestion){
   if(key==='tab'||key===' '&&!S.desktop){e.preventDefault();acceptPrediction();return}
   if(key==='escape'){e.preventDefault();dismissed=chat.messages.at(-1).id;updateSend();return}
  }
  if(key==='enter'&&!e.shiftKey&&!e.altKey){
   e.preventDefault();if((!job||window.LocalTasks)&&!e.repeat)send(null,null,!!ctrl)
  }
 }
 function shortcut(e){
  if(composing(e)||e.defaultPrevented||modal.open||e.getModifierState?.('AltGraph'))return;
  const ctrl=e.ctrlKey||e.metaKey,shift=e.shiftKey,alt=e.altKey;
  let key=e.key.toLowerCase();
  if(e.code==='Semicolon')key=';';
  if(e.code==='BracketLeft')key='[';
  if(e.code==='BracketRight')key=']';
  const combo=(ctrl?'ctrl+':'')+(alt?'alt+':'')+(shift?'shift+':'')+(key==='escape'?'esc':key);
  if(!ctrl&&!alt&&!['shift+esc','f3','shift+f3'].includes(combo))return;
  if(!editing(e.target)&&combo==='ctrl+v'&&!isMissing&&!recorder){focusDraft();return}
  if(recorder&&combo==='ctrl+shift+d'){e.preventDefault();if(!e.repeat)recorder();return}
  if(manualReview||recorder||chatMenuAnchor)return;
  // Never take native text-editing keys away from another input.
  if(editing(e.target)&&e.target!==draft&&!['ctrl+k','ctrl+f','shift+esc','ctrl+/'].includes(combo))return;
  const extras={
   'ctrl+k':palette,'ctrl+shift+p':palette,'ctrl+f':findInChat,
   'ctrl+g':()=>findNext(1),'ctrl+shift+g':()=>findNext(-1),f3:()=>findNext(1),'shift+f3':()=>findNext(-1),
   'ctrl+alt+a':()=>changeChat(1,true),
   'ctrl+tab':()=>changeChat(1),'ctrl+pagedown':()=>changeChat(1),'ctrl+shift+]':()=>changeChat(1),
   'ctrl+shift+tab':()=>changeChat(-1),'ctrl+pageup':()=>changeChat(-1),'ctrl+shift+[':()=>changeChat(-1)
  };
  let action=extras[combo];
  if(/^ctrl\+(?:[1-9]|alt\+[1-6])$/.test(combo)){
   const item=results.chats?.[Number(key)-1];
   if(item)action=()=>openChat(item.id)
  }
  if(!action)action=actions().find(([,keys])=>keys.toLowerCase().split(', ').includes(combo))?.[2];
  if(!action)return;
  e.preventDefault();if(!e.repeat)action()
 }
 function install(){
  const text=el('span','ellipsis');text.dir='auto';
  prediction=box('draft-prediction',text,button('',acceptPrediction));
  prediction.id='draftSuggestion';prediction.hidden=true;
  draft.after(prediction);
  slash=box('stack command-list');slash.id='draftCommands';slash.hidden=true;
  slash.setAttribute('role','listbox');slash.setAttribute('aria-label','Commands');
  slash.onmousedown=e=>e.preventDefault();
  $('composer').before(slash);
  draft.setAttribute('aria-controls',slash.id);
  draft.setAttribute('aria-autocomplete','list');
  draft.onblur=hideCommands;
  draft.onbeforeinput=e=>{
   // Soft keyboards may send beforeinput without a corresponding keydown.
   if(suggestion&&!S.desktop&&!e.isComposing&&e.cancelable&&e.inputType==='insertText'&&e.data===' '){
    e.preventDefault();acceptPrediction();return
   }
   if(e.inputType==='historyUndo'||e.inputType==='historyRedo'){
    e.preventDefault();stepHistory(e.inputType==='historyRedo');return
   }
   before=snapshot()
  };
  draft.oninput=e=>{
   remember(before||last,e?.inputType);fit();hideCommands();
   if(!e?.isComposing&&e?.inputType==='insertText')suggestCommands()
  };
  draft.onpaste=paste;draft.onkeydown=onKey;
  document.addEventListener('paste',e=>{
   if(e.defaultPrevented||editing(e.target)||modal.open||recorder||isMissing||manualReview)return;
   focusDraft();paste(e)
  });
  reset()
 }
 function insert(text){
  const old=snapshot();
  draft.setRangeText(text,old.start,old.end,'end');
  remember(old);hideCommands();fit();
  if(draft.selectionEnd===draft.value.length)draft.scrollTop=draft.scrollHeight
 }
 return {install,reset,replace,update,shortcut,options}
})();
