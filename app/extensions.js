/* Desktop opt-in. Tool responses never become markup or executable commands. */
window.LocalExtensions=(()=>{
 function compose(prefix){
  if(files.length||sources||picture||videoShape)return notify('Remove attachments and sources before using these tools.');
  const question=draft.value.replace(/^\/(?:mcp|(?:browse|page)\s+\S+)\s*/i,'');
  close();
  DraftControls.replace(prefix+' '+question);
  draft.focus();
 }
 function browser(root){
  if(S.preferences.web==='off')return box('extension-card',el('strong','','Web access is off'),
    small('Enable web access in Tools to read public pages. Local connectors still work offline.'));
  const url=input('','https://…');
  url.type='url';url.autocomplete='off';url.spellcheck=false;
  const start=button('Ask about this page',()=>{
   if(!/^https:\/\/\S+$/i.test(url.value.trim())){url.focus();return notify('Enter a public HTTPS address.')}
   compose('/browse '+url.value.trim())
  },'primary');
  const interactive=button('Open interactive browser',async()=>{
   if(!/^https:\/\/\S+$/i.test(url.value.trim())){url.focus();return notify('Enter a public HTTPS address.')}
   if(files.length||sources||picture||videoShape)return notify('Remove attachments first.');
   interactive.disabled=true;
   try{
    const reply=await reviewedAction('extensions',{action:'interactive',url:url.value.trim(),chat:chat?.id||null},root);
    if(reply?.page&&root.isConnected&&modal.open){
     compose('/page '+reply.page);
     notify('Add a question and send within 10 minutes. The excerpt is for this local answer only.')
    }
   }catch(e){notify(e.message)}finally{interactive.disabled=false}
  });
  url.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();start.click()}};
  return box('extension-card',el('strong','','Read a public page'),
    small('Add /browse and a public HTTPS address before your question. Approve each page before it opens. The browser can find text, expand details and follow links. It sends no prompt, cookies or files.'),
    field('Page address',url),box('extension-actions',start,interactive),
    small('For login or forms, open a separate private browser. You control the page. Select text or review the visible page before sharing. The window closes after 15 minutes.'))
 }
 function registration(run){
  const name=input('','Name this connector');
  const folder=input('','Absolute path to a working folder');
  const script=input('','Absolute path to a standalone Python file');
  for(const node of [name,folder,script]){node.autocomplete='off';node.spellcheck=false}
  const choice=select([['folder','Built-in folder reader'],['mail','Maildir or EML folder'],
   ['calendar','Local ICS calendar'],['sqlite','SQLite database'],['home','Home Assistant'],
   ['script','Python MCP server over stdio']],'folder');
  const token=input('','Absolute path to private token file');
  token.autocomplete='off';token.spellcheck=false;
  const tokenField=field('Token file',token);
  const path=field('Server file',script),label=field('Working folder',folder);
  const hint=small('');name.maxLength=42;
  function refreshFields(){
   const type=choice.value;
   path.hidden=type!=='script';tokenField.hidden=type!=='home';
   folder.placeholder=type==='home'?'http://127.0.0.1:8123':type==='sqlite'?'Absolute database path':'Absolute folder path';
   label.firstChild.textContent=({script:'Working folder (optional)',home:'Local server',sqlite:'Database'})[type]||'Working folder';
   hint.textContent={
    script:'Use a trusted standalone Python script with standard library dependencies. It runs offline on a read-only copy of up to 16 MiB and 1,000 entries.',
    folder:'Read non-hidden files in a folder you choose. Up to 16 MiB and 1,000 entries.',
    mail:'Search plain text from up to 100 recent messages. Drafts are new .eml files. No outgoing mail.',
    calendar:'Read events or create a new .ics file. Recurring dates are listed without expansion.',
    sqlite:'List ordinary tables and preview up to 25 rows. Read-only.',
    home:'Use a private LAN IP with HTTPS or loopback HTTP. Enter a path to a token file with mode 600. Never paste the token. Read entities or switch named lights.'
   }[type]
  }
  choice.onchange=refreshFields;refreshFields();
  const add=button('Review connection',()=>{
   const custom=choice.value==='script';
   if(!name.value.trim())return name.focus();
   if(custom&&!script.value.trim())return script.focus();
   if(!custom&&!folder.value.trim())return folder.focus();
   if(choice.value==='home'&&!token.value.trim())return token.focus();
   run({action:'register',kind:choice.value,tokenPath:choice.value==='home'?token.value.trim():'',name:name.value.trim(),folder:folder.value.trim(),script:custom?script.value.trim():'',
        chat:chat?.id||null},true)
  },'primary');
  return box('extension-card',el('strong','','Add a local connector'),field('Server',choice),hint,
    field('Name',name),path,label,tokenField,
    small('Use a dedicated source. Review each tool separately, including in Full access.'),
    box('extension-actions',add))
 }
 function connection(id,profile,run){
  const section=box('extension-card',el('strong','',profile.name),
   small(profile.kind||profile.script||'Built-in folder reader'),small(profile.folder||'No working folder'));
  const checkboxes=[];
  for(const [name,tool] of Object.entries(profile.tools)){
   const checkbox=input();checkbox.type='checkbox';checkbox.value=name;
   checkbox.checked=profile.enabled.includes(name);checkboxes.push(checkbox);
   const item=el('label','extension-tool');
   item.append(checkbox,box('',el('span','',name),small(tool.description)));
   section.append(item)
  }
  const save=button('Save tools',()=>run({action:'enable',id,enabled:checkboxes.filter(n=>n.checked).map(n=>n.value)}),'primary');
  const remove=button('Disconnect',()=>run({action:'remove',id}),'danger-text');
  section.append(box('extension-actions',save,remove));
  return section
 }
 async function open(section){
  if(!S.desktop)return;
  const root=box('extension-settings',small('Loading…'));
  dialog('Local connectors and browser',root);
  async function run(body,review=false){
   if(root.getAttribute('aria-busy')==='true')return;
   root.setAttribute('aria-busy','true');
   root.querySelectorAll('button').forEach(n=>n.disabled=true);
   try{
    const response=review?await reviewedAction('extensions',body,root):await post('extensions',body);
    if(!response||response.denied||!root.isConnected||!modal.open)return;
    const rows=Object.entries(response.connectors);
    const enabled=rows.some(([,profile])=>profile.enabled.length>0);
    const intro=box('extension-card',el('strong','','Local MCP tools'),
     small('Start a question with /mcp to use enabled tools. Each call needs your approval, including in Full access. No browser or desktop commands run on these turns.'));
    if(enabled)intro.append(box('extension-actions',button('Use in chat',()=>compose('/mcp'),'primary')));
    if(rows.length)intro.append(small('Select the tools you trust, then choose Save tools for each connector.'));
    const nodes=[small('Requires desktop access and local tools. Your existing draft is kept. Nothing runs until you approve it.'),
      browser(root),intro,...rows.map(([id,profile])=>connection(id,profile,run)),
      registration(run),box('extension-actions',button('Back to tools',()=>settings('Tools')))];
    root.replaceChildren(...nodes);
    if(body.action==='list'&&section==='browse')root.querySelector('input[type=url]')?.focus();
    if(body.action==='list'&&section==='mcp'){
     if(enabled){compose('/mcp');return}
     intro.scrollIntoView({block:'start'})
    }
    if(body.action!=='list'){
     const feedback=small(({register:'Connected. Select tools to enable them.',enable:'Tool selection saved.',remove:'Connector removed.'})[body.action]);
     feedback.setAttribute('role','status');intro.prepend(feedback);intro.scrollIntoView({block:'nearest'})
    }
   }catch(error){if(root.isConnected)notify(error.message)}
   finally{root.removeAttribute('aria-busy');root.querySelectorAll('button').forEach(n=>n.disabled=false)}
  }
  await run({action:'list'})
 }
 return {open}
})();
