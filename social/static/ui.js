const icons={home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',calendar:'M3 5h18v16H3z M7 3v4m10-4v4M3 10h18',campaigns:'M3 10l17-6v15L3 14z M6 16l2 5h3l-1-5',analytics:'M4 20v-6m7 6V5m7 15V9',reports:'M5 3h10l4 4v14H5z M9 11h6m-6 5h6',activity:'M2 12h5l3-9 4 18 3-9h5',brand:'M4 20l5-1 12-12-4-4L5 15z M13 7l4 4',coaches:'M4 21v-3a6 5 0 0 1 12 0v3M6 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0M18 5q6 3 0 6m0 4q4 1 3 6',connections:'M9 15l6-6M6 12l-2 2c-5 5 1 11 6 6l3-3M11 7l3-3c5-5 11 1 6 6l-2 2',settings:'M4 7h6m4 0h6M4 17h10m4 0h2M10 5h4v4h-4zM14 15h4v4h-4z',library:'M3 4h18v16H3z M3 17l6-6 4 4 3-3 5 5M15 8h1',Reel:'M4 4h16v16H4z M10 8l6 4-6 4z',Carousel:'M3 6h15v15H3z M6 3h15v15',Story:'M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0M12 7v10M7 12h10',cost:'M17 7C15 2 6 4 7 9s11 1 10 7-10 5-11 1M12 2v20'}
document.querySelectorAll('i').forEach(el=>el.innerHTML='<svg viewBox="0 0 24 24"><path d="'+(icons[el.dataset.icon]||icons.library)+'"/></svg>')
const side=document.querySelector('aside')
document.addEventListener('click',async e=>{
 const b=e.target
 if(b.id==='menu')side.classList.toggle('open')
 else if(!side?.contains(b))side?.classList.remove('open')
 if(b.hasAttribute('data-confirm')&&!confirm(b.innerText+'?'))e.preventDefault()
 if(b.dataset.key||b.dataset.mode){
 document.querySelectorAll('[data-key],[data-mode]').forEach(x=>x.disabled=true)
 try{const res=await fetch('/',{method:'POST',body:new URLSearchParams({csrfmiddlewaretoken:document.querySelector('[name=csrfmiddlewaretoken]').value,op:'frequency',field:b.dataset.key||'ai',value:b.dataset.value||b.dataset.mode})})
 if(!res.ok)alert('Check weekly limits and sign-in.')}finally{location.reload()}
 }
})
document.querySelector('#upload')?.addEventListener('submit',async e=>{
 e.preventDefault()
 const form=e.target,out=form.querySelector('output'),files=[...form.file.files]
 out.textContent=''
 form.querySelector('button').disabled=true
 for(const file of files)await new Promise(done=>{
 const data=new FormData(form),xhr=new XMLHttpRequest()
 data.set('file',file);data.set('op','upload')
 xhr.open('POST',location.pathname);xhr.responseType='json'
 xhr.upload.onprogress=e=>form.querySelector('progress').value=100*e.loaded/e.total
 xhr.onloadend=()=>{out.textContent+=file.name+' · '+(xhr.response?.id?'Uploaded':xhr.response?.error||'Upload failed')+'\n';done()}
 xhr.send(data)
 })
 form.querySelector('button').disabled=false
 if(location.pathname==='/library'&&out.textContent.split('Uploaded').length===files.length+1)location.reload()
})
