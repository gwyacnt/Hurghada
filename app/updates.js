'use strict';
// Local checks are inert until the desktop user enables them. No update
// executable or shell command is loaded from the release metadata.
window.LocalUpdates=(()=>{
 const request=(action,data={})=>post('updates',{action,...data});
 async function checkDue(){
  try{
   const r=await request('auto');
   if(r.checkedNow&&r.available&&!r.error)notify('Hurghada '+r.latest+' is available in Settings → Privacy.')
  }catch{/* An offline or busy update service must not interrupt a chat. */}
 }
 function boot(){
  if(!S.desktop)return;
  checkDue();setInterval(checkDue,60*60*1000)
 }
 function panel(){
  const root=box('group');
  const status=el('div','');status.setAttribute('role','status');
  async function load(action,data){
   root.querySelectorAll('button,input').forEach(n=>n.disabled=true);
   status.textContent=action==='stage'?'Downloading the release ZIP…':action==='check'?'Checking GitHub…':'';
   try{render(await request(action,data))}
   catch(e){
    root.querySelectorAll('button,input').forEach(n=>n.disabled=false);
    status.textContent=e.message;
    if(!root.querySelector('button'))root.append(button('Refresh',()=>load('status'),'click'))
   }
  }
  function render(r){
   const enabled=input(),downloads=input();
   enabled.type=downloads.type='checkbox';enabled.checked=r.enabled;downloads.checked=r.downloads;
   const automatic=input();
   automatic.type='checkbox';automatic.checked=!!r.automatic;
   const save=button('Save preferences',()=>load('configure',{enabled:enabled.checked,downloads:downloads.checked,publisher:automatic.checked?r.publisher:''}),'click');
   function change(){
    downloads.disabled=!enabled.checked;
    if(downloads.disabled)downloads.checked=false;
    automatic.disabled=!r.publisher||!downloads.checked;
    if(automatic.disabled)automatic.checked=false;
    save.disabled=enabled.checked===r.enabled&&downloads.checked===r.downloads&&automatic.checked===!!r.automatic
   }
   enabled.onchange=downloads.onchange=automatic.onchange=change;change();
   const check=button('Check now',()=>load('check'),'click');
   root.replaceChildren(el('strong','','App updates · '+r.installed),
    p('Checks contact GitHub for public release information. GitHub sees your IP address. No chat, file, model or account data is sent.'),
    box('line',enabled,'Check daily while the desktop app is open'),
    box('line',downloads,'Download new source ZIPs in the background'),
    box('line',automatic,'Install verified code updates on next backend start'),
    small(r.publisher?'Trust this publisher for automatic updates only after checking its SHA-256 fingerprint. '+r.publisher:'Automatic installation needs a verified Ed25519 public key in data/updates/publisher.pem.'),
    box('line',save,check),status);
   automatic.setAttribute('aria-label','Install signed code updates automatically');
   enabled.setAttribute('aria-label','Check daily for releases');
   downloads.setAttribute('aria-label','Download update ZIPs automatically');
   status.textContent=r.error||(actionText(r));
   if(r.latest){
    const link=el('a','click','Review '+r.latest+' on GitHub');
    link.href='https://github.com/gwyacnt/Hurghada/releases/tag/'+encodeURIComponent(r.latest);
    link.rel='noopener noreferrer';
    const actions=box('line',link);
    if(r.available&&r.staged!==r.latest)actions.append(button('Download source ZIP',()=>load('stage',{tag:r.latest}),'click'));
    root.append(actions)
   }
   if(r.staged){
    const location=el('code','',r.path),checksum=el('code','',r.digest);
    location.style.overflowWrap=checksum.style.overflowWrap='anywhere';
    root.append(el('strong','','Downloaded '+r.staged),location,small('Local SHA-256'),checksum,
     box('line',button('Copy path',()=>copyText(r.path),'click'),button('Remove ZIP',()=>load('remove'),'click')));
    if(r.available&&r.latest===r.staged){
     const signer=small('Checking publisher trust…');root.append(signer);
     const show=v=>{
      signer.textContent=v.error||(!v.trusted?'No trusted signing key. Review the release before manually running bash setup.':('Publisher key · '+v.fingerprint));
      if(v.trusted){
       const act=button(v.armed?'Cancel scheduled update':'Verify and install on next service start',async()=>{
        act.disabled=true;
        try{await post('signed_updates',{action:v.armed?'cancel':'arm',tag:r.staged,digest:r.digest});await load('status')}
        catch(e){signer.textContent=e.message;act.disabled=false}
       },'click');
       signer.after(act)
      }
     };
     post('signed_updates',{action:'status'}).then(show).catch(e=>{signer.textContent=e.message})
    }
   }
   root.append(small('Only updates signed by a locally trusted publisher can be scheduled for installation.'))
  }
  function actionText(r){
   if(!r.checked)return 'No checks yet.';
   const result=r.available?'Release '+r.latest+' is available.':'No newer stable release found.';
   return result+' Last checked '+date(r.checked,true)+'.'
  }
  root.append(status);load('status');return root
 }
 return {boot,panel}
})();
