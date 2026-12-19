const $=s=>document.getElementById(s), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state=null,selected=1,editing=null,revision=0,working=false,toastTimer;
async function photoData(input){const file=input.files[0];if(!file)return undefined;if(file.size>25000000)throw Error('Файл больше 25 МБ');const url=URL.createObjectURL(file);try{const img=new Image();img.src=url;await img.decode();const scale=Math.min(1,900/Math.max(img.width,img.height));const c=document.createElement('canvas');c.width=Math.max(1,Math.round(img.width*scale));c.height=Math.max(1,Math.round(img.height*scale));const ctx=c.getContext('2d');ctx.fillStyle='#291016';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(img,0,0,c.width,c.height);return c.toDataURL('image/jpeg',.88)}catch{throw Error('Не удалось открыть фото. Используйте JPG, PNG или WebP.')}finally{URL.revokeObjectURL(url)}}
const labels={ready:'Ожидание',open:'Открыто',closed:'Завершено'};
async function api(path,data){const opts=data===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)};let r=await fetch(path,opts),d=await r.json();if(!r.ok){let e=Error(d.error||'Ошибка');e.status=r.status;throw e}return d}
function toast(msg){$('toast').textContent=msg;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4500)}
function loginView(){state=null;$('app').hidden=true;$('login').hidden=false}
function mainView(){let first=$('app').hidden;$('login').hidden=true;$('app').hidden=false;if(first){$('guestUrl').value=localStorage.getItem('aw_guest_url')||location.origin+'/';updateQR();}}
function status(s){return `<span class="status ${s==='open'?'open':''}"><span class="dot"></span>${labels[s]}</span>`}
function render(){if(!state)return;let n=state.nominations.find(x=>x.id===selected);if(!n)return;$('nav').innerHTML=state.nominations.map(x=>`<button class="navitem ${x.id===selected?'current':''}" data-id="${x.id}"><span class="num">${String(x.id).padStart(2,'0')}</span><span class="navtitle">${esc(x.title)}<small>${state.active===x.id?'На экране · ':''}${labels[x.status]} · ${x.total} гол.</small></span></button>`).join('');$('nav').querySelectorAll('button').forEach(b=>b.onclick=()=>{endRename();selected=Number(b.dataset.id);$('addForm').reset();render()});const live=state.nominations.find(x=>x.id===state.active);$('live').textContent=live?live.title+' · '+labels[live.status]:'Ожидание';$('hide').disabled=!live;$('nomNum').textContent=`Номинация ${String(n.id).padStart(2,'0')} / 05`;$('nomTitle').textContent=n.title;$('nomStatus').innerHTML=status(n.status);$('total').textContent=n.total;$('select').disabled=state.active===n.id;$('open').disabled=n.status==='open'||n.candidates.length<2;$('close').disabled=n.status!=='open';$('reset').disabled=n.status==='open';$('candidateName').disabled=n.status==='open';$('candidateSubtitle').disabled=n.status==='open';$('addButton').disabled=n.status==='open';$('candidatePhoto').disabled=n.status==='open';let ranked=[...n.candidates].sort((a,b)=>b.votes-a.votes||a.id-b.id);$('results').innerHTML=ranked.length?ranked.map(c=>{let pct=n.total?Math.round(c.votes/n.total*100):0;return `<div class="resultrow"><div class="resultline"><strong>${esc(c.name)}${n.total&&c.votes===ranked[0].votes?' <span title="Лидер">✦</span>':''}</strong><span>${c.votes} · ${pct}%</span></div><div class="track"><i style="width:${pct}%"></i></div></div>`}).join(''):'<div class="empty">Добавьте номинантов, чтобы увидеть результаты.</div>';$('candidates').innerHTML=n.candidates.length?n.candidates.map(c=>`<div class="candidate-edit"><span class="portrait admin-portrait">${c.photo?`<img src="${esc(c.photo)}" alt="">`:`<span>✦</span>`}</span><div class="info"><strong>${esc(c.name)}</strong>${c.subtitle?`<small>${esc(c.subtitle)}</small>`:''}</div><button class="secondary tiny" data-edit="${c.id}" ${n.status==='open'||c.votes?'disabled':''}>Изменить</button><button class="danger tiny" data-del="${c.id}" ${n.status==='open'||c.votes?'disabled':''}>Удалить</button></div>`).join(''):'<div class="empty">Список пока пуст. Добавьте минимум двух номинантов.</div>';$('candidates').querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>{let c=n.candidates.find(x=>x.id===Number(b.dataset.edit));editing={id:c.id,nomination:n.id};$('editName').value=c.name;$('editSubtitle').value=c.subtitle;$('editPhoto').value='';$('removePhoto').checked=false;$('modal').hidden=false;$('editName').focus()});$('candidates').querySelectorAll('[data-del]').forEach(b=>b.onclick=()=>{if(confirm('Удалить номинанта?'))action('delete',{id:Number(b.dataset.del)})});}
async function refresh(){if(working)return;let v=revision;try{const d=await api('/api/admin/state');if(v!==revision||working)return;state=d;mainView();$('adminConnection').hidden=true;render()}catch(e){if(v!==revision)return;if(e.status===401)loginView();else{$('adminConnection').hidden=false;if(!state)loginView()}}}
async function action(name,extra={}){if(working)return false;working=true;revision++;try{const d=await api('/api/admin/'+name,{nomination:selected,...extra});state=d;render();toast('Изменения сохранены');return true}catch(e){toast(e.message);if(e.status===401)loginView();return false}finally{working=false}}
$('loginForm').onsubmit=async e=>{e.preventDefault();$('loginError').textContent='';try{await api('/api/login',{password:$('password').value});$('password').value='';await refresh()}catch(e){$('loginError').textContent=e.message}};
$('logout').onclick=async()=>{try{await api('/api/admin/logout',{});revision++;loginView()}catch(e){toast(e.message)}};
$('select').onclick=()=>action('select');$('open').onclick=()=>action('open');$('close').onclick=()=>action('close');$('hide').onclick=()=>action('hide');$('reset').onclick=()=>{if(confirm('Удалить все голоса в этой номинации? Это действие нельзя отменить.'))action('reset')};
$('addForm').onsubmit=async e=>{e.preventDefault();try{const photo=await photoData($('candidatePhoto'));if(await action('add',{name:$('candidateName').value,subtitle:$('candidateSubtitle').value,photo})){$('addForm').reset();$('candidateName').focus()}}catch(e){toast(e.message)}};
$('editForm').onsubmit=async e=>{e.preventDefault();try{const photo=$('removePhoto').checked?'':await photoData($('editPhoto'));if(await action('edit',{...editing,name:$('editName').value,subtitle:$('editSubtitle').value,photo}))$('modal').hidden=true}catch(e){toast(e.message)}};$('cancelEdit').onclick=()=>$('modal').hidden=true;
function updateQR(){try{let u=new URL($('guestUrl').value);if(!['http:','https:'].includes(u.protocol))throw Error();u.hash='';const url=u.href;localStorage.setItem('aw_guest_url',url);$('qrLink').textContent=url;const src='/api/admin/qr?url='+encodeURIComponent(url);$('qr').src=src;$('qrDownload').href=src}catch{toast('Укажите корректную ссылку на голосование')}}$('qrForm').onsubmit=e=>{e.preventDefault();updateQR()};$('copyLink').onclick=async()=>{try{await navigator.clipboard.writeText($('qrLink').textContent);toast('Ссылка скопирована')}catch{$('guestUrl').select();toast('Выделена ссылка — скопируйте её вручную')}};
refresh();setInterval(refresh,2000);

function endRename(){
  $('renameForm').hidden=true;
  $('rename').hidden=false;
}
$('rename').onclick=()=>{
  $('newTitle').setCustomValidity('');
  $('newTitle').value=state.nominations.find(n=>n.id===selected).title;
  $('rename').hidden=true;
  $('renameForm').hidden=false;
  $('newTitle').select();
};
$('cancelRename').onclick=endRename;
$('newTitle').oninput=()=>$('newTitle').setCustomValidity('');
$('renameForm').onsubmit=async e=>{
  e.preventDefault();
  const input=$('newTitle'), title=input.value.trim(), id=selected;
  if(!title){
    input.setCustomValidity('Введите название');
    input.reportValidity();
    return;
  }
  if(await action('rename',{title}) && selected===id) endRename();
};
