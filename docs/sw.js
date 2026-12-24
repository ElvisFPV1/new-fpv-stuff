// Keeps the last page and lists for when there is no connection. Online, everything always comes from the network.
const C='nfs-1';
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x.startsWith('nfs-')&&x!==C).map(x=>caches.delete(x)))).then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{
  const r=e.request,u=new URL(r.url);
  if(r.method!=='GET')return;
  const font=/^fonts\.(googleapis|gstatic)\.com$/.test(u.host);
  if(u.origin!==location.origin&&!font)return;// product pictures are not kept
  const key=font?r.url:u.origin+u.pathname;// news files are fetched with ?t=..., keep one copy of each
  e.respondWith(fetch(r).then(res=>{
    if(res.ok||(font&&res.type==='opaque')){const copy=res.clone();e.waitUntil(caches.open(C).then(c=>c.put(key,copy)).catch(()=>{}))}
    return res;
  }).catch(err=>caches.open(C).then(c=>c.match(key)).then(m=>{if(m)return m;throw err})));
});
