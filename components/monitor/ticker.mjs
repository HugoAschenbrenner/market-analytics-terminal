export default function({data,parentElement,setTriggerValue}) {
 const root=parentElement.querySelector('.ticker');
 // Unchanged component data may not cause another render. Back off locally
 // until the last read finishes, the view unmounts or the retry budget expires.
 clearTimeout(root.progressTimer);
 if(data.pending){
  const check=()=>{
   const step=Number(root.dataset.step||0);
   if(!root.isConnected || step>=24)return;
   root.dataset.step=String(step+1);
   setTriggerValue('progress',step+1);
   root.progressTimer=setTimeout(check,[400,700,1000][step]||1500);
  };
  root.progressTimer=setTimeout(check,220);
 }else delete root.dataset.step;
 root.style.cssText=`--bg:${data.tokens.surface};--fg:${data.tokens.text_primary};--muted:${data.tokens.text_secondary};--line:${data.tokens.border};--up:${data.tokens.positive};--down:${data.tokens.negative};--accent:${data.tokens.accent}`;
 const strip=document.createElement('div'); strip.className='strip';
 for(let repeat=0;repeat<2;repeat++){
  const group=document.createElement('div');group.className='group';
  if(repeat)group.setAttribute('aria-hidden','true');
  for(const item of data.items){
   const button=document.createElement('button');button.type='button';button.title=item.detail;button.setAttribute('aria-label',item.detail);
   if(repeat)button.tabIndex=-1;
   const name=document.createElement('b');name.textContent=item.name;
   const level=document.createElement('span');level.textContent=item.level;
   const move=document.createElement('span');move.textContent=item.move;move.className=item.sign;
   button.append(name,level,move);button.onclick=()=>setTriggerValue('clicked',item.id);group.append(button);
  }
  strip.append(group);
 }
 root.replaceChildren(strip);
}
