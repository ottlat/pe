import fs from "node:fs/promises";
import { gzipSync } from "node:zlib";
import { execFileSync } from "node:child_process";
import { collectDirectv } from "./directv.js";
const countries = [{code:"pe",id:28,locale:"es-PE",name:"Perú"},{code:"co",id:33,locale:"es-CO",name:"Colombia"},{code:"cl",id:26,locale:"es-CL",name:"Chile"},{code:"ar",id:29,locale:"es-AR",name:"Argentina"}];
const now = Math.floor(Date.now()/1000), from = now-7200, to = now+259200, chunkSize=25;
const esc = v => String(v ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&apos;");
const list = v => Array.isArray(v) ? v : Array.isArray(v?.List) ? v.List : Array.isArray(v?.Content) ? v.Content : [];
function slug(v){return String(v??"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[^a-z0-9]/g,"");}
function epoch(v){ if(typeof v==="number" || (typeof v==="string" && /^\d{9,13}$/.test(v))){const n=Number(v);return n>1e12?Math.floor(n/1000):Math.floor(n);} const n=Date.parse(v);return Number.isNaN(n)?NaN:Math.floor(n/1000); }
function stamp(v){const n=epoch(v);if(!Number.isFinite(n))return null;const d=new Date(n*1000),p=x=>String(x).padStart(2,"0");return String(d.getUTCFullYear())+p(d.getUTCMonth()+1)+p(d.getUTCDate())+p(d.getUTCHours())+p(d.getUTCMinutes())+p(d.getUTCSeconds())+" +0000";}
async function json(url){const r=await fetch(url,{headers:{accept:"application/json","user-agent":"ottlat-pe-epg/1.0"},signal:AbortSignal.timeout(30000)});if(!r.ok)throw Error("HTTP "+r.status+" "+r.statusText);return r.json();}
async function collect(c){const base="https://contentapi-"+c.code+".cdn.telefonica.com/"+c.id+"/default/"+c.locale;const cat=await json(base+"/contents/all?contentTypes=LCH&ca_active=true&orderBy=contentOrder&limit=1000");const raw=list(cat?.Content);if(!raw.length)throw Error("Catálogo sin Content.List");const map=new Map(raw.filter(x=>x?.Pid).map(x=>[String(x.Pid),x]));const pids=[...map.keys()],programs=[],channelIds=new Map(),usedIds=new Set();for(const [pid,x] of map){const display=x.Name||x.ChannelName||x.CallLetter||pid;const key=slug(display)||slug(x.CallLetter)||pid.toLowerCase();let id="movistar."+c.code+"."+key;if(usedIds.has(id))id+="-"+slug(pid);usedIds.add(id);channelIds.set(pid,id);}
for(let i=0;i<pids.length;i+=chunkSize){const q=new URLSearchParams({fields:"Title,ChannelName,Description,CallLetter,Start,End,LiveChannelPid",orderBy:"START_TIME:a",filteravailability:"true",liveChannelPids:pids.slice(i,i+chunkSize).join(","),starttime:String(from),endtime:String(to)});const data=await json(base+"/schedules?"+q.toString());for(const x of list(data?.Content)){const pid=String(x.LiveChannelPid??x.liveChannelPid??"");if(!map.has(pid))continue;const start=stamp(x.Start),stop=stamp(x.End);if(!start||!stop||epoch(x.End)<=epoch(x.Start))continue;programs.push({channel:channelIds.get(pid),start,stop,title:x.Title||"Sin título",desc:x.Description||""});}}
const channels=[...map].map(([pid,x])=>({id:channelIds.get(pid),name:x.Name||x.ChannelName||x.CallLetter||pid,number:x.ChannelNumber||"",call:x.CallLetter||""}));return {country:c,channels,programs};}
function collectGatotv(){
  const python = process.platform === "win32" ? "python" : "python3";
  const raw = execFileSync(python, ["scripts/gatotv.py"], {encoding:"utf8",stdio:["ignore","pipe","inherit"],env:process.env,maxBuffer:64*1024*1024});
  const data = JSON.parse(raw);
  if (!Array.isArray(data.channels) || !Array.isArray(data.programmes) || data.channels.length < 10 || data.programmes.length < 30) throw Error("Resultado insuficiente de GatoTV.");
  return {channels:data.channels,programmes:data.programmes.map(p=>({channel:p.channel,start:stamp(p.start),stop:stamp(p.stop),title:p.title||"Sin título",desc:p.desc||""}))};
}
function collectProgramadorX(){
  const python = process.platform === "win32" ? "python" : "python3";
  const raw = execFileSync(python, ["scripts/programadorx.py"], {encoding:"utf8",stdio:["ignore","pipe","inherit"],env:process.env,maxBuffer:64*1024*1024});
  const data = JSON.parse(raw);
  if (!Array.isArray(data.channels) || !Array.isArray(data.programmes) || data.channels.length < 1 || data.programmes.length < 1) throw Error("Resultado insuficiente de ProgramadorX.");
  return {channels:data.channels,programmes:data.programmes};
}
const results=[],errors=[];for(const c of countries){try{const r=await collect(c);results.push(r);console.log(c.code+": "+r.channels.length+" canales, "+r.programs.length+" programas");}catch(e){errors.push({country:c.code,error:e.message});console.error(c.code+": "+e.message);}}
function decodeXml(value){return String(value??"").replace(/&lt;/g,"<").replace(/&gt;/g,">").replace(/&quot;/g,'"').replace(/&apos;/g,"'").replace(/&amp;/g,"&");}
function directvFromXml(xml){
  const channels=[],programmes=[];
  const channelRe=/<channel\\s+id="(directv\\.pe\\.[^"]+)"[^>]*>([\\s\\S]*?)<\\/channel>/g;
  let m;
  while((m=channelRe.exec(xml))){
    const names=[...m[2].matchAll(/<display-name>([\\s\\S]*?)<\\/display-name>/g)].map(x=>decodeXml(x[1].trim()));
    const icon=m[2].match(/<icon\\s+src="([^"]+)"/);
    channels.push({id:m[1],name:names[0]||m[1],number:names[1]||"",icon:icon?decodeXml(icon[1]):""});
  }
  const programmeRe=/<programme\\s+start="([^"]+)"\\s+stop="([^"]+)"\\s+channel="(directv\\.pe\\.[^"]+)"[^>]*>([\\s\\S]*?)<\\/programme>/g;
  while((m=programmeRe.exec(xml))){
    const title=m[4].match(/<title(?:\\s+[^>]*)?>([\\s\\S]*?)<\\/title>/);
    const desc=m[4].match(/<desc(?:\\s+[^>]*)?>([\\s\\S]*?)<\\/desc>/);
    programmes.push({channel:m[3],start:m[1],stop:m[2],title:title?decodeXml(title[1].trim()):"Sin título",desc:desc?decodeXml(desc[1].trim()):""});
  }
  if(channels.length<50||programmes.length<500)throw Error("Respaldo DIRECTV incompleto: "+channels.length+" canales y "+programmes.length+" programas.");
  return {channels,programmes};
}
async function loadDirectvFallback(){
  const urls=[
    "https://raw.githubusercontent.com/ottlat/pe/gh-pages/epg.xml",
    "https://raw.githubusercontent.com/ottlat/pe/backup/pe-gh-pages-before-programadorx-2026-12-26/epg.xml"
  ];
  let lastError;
  for(const url of urls){
    try{
      const response=await fetch(url,{headers:{"user-agent":"ottlat-pe-epg/1.0"},signal:AbortSignal.timeout(90000)});
      if(!response.ok)throw Error("HTTP "+response.status);
      const data=directvFromXml(await response.text());
      console.log("DIRECTV: respaldo conservado desde "+url+" ("+data.channels.length+" canales, "+data.programmes.length+" programas).");
      return data;
    }catch(error){lastError=error;console.warn("No se pudo usar respaldo DIRECTV "+url+": "+error.message);}
  }
  throw lastError||Error("No existe respaldo DIRECTV utilizable.");
}
try {
  const directv = await collectDirectv();
  results.push({country:{code:"dtv",name:"DIRECTV Perú"},channels:directv.channels.map(c=>({id:c.id,name:c.name,number:c.number,icon:c.icon})),programs:directv.programmes,fallback:false});
  console.log("directv: "+directv.channels.length+" canales, "+directv.programmes.length+" programas (en vivo)");
} catch (e) {
  console.warn("DIRECTV Perú en vivo no disponible: "+e.message);
  try {
    const directv=await loadDirectvFallback();
    results.push({country:{code:"dtv",name:"DIRECTV Perú"},channels:directv.channels,programs:directv.programmes,fallback:true});
  } catch(fallbackError) {
    throw Error("Se cancela la publicación para no eliminar DIRECTV del XML: "+fallbackError.message);
  }
}
try { const gatotv = collectGatotv(); results.push({country:{code:"gatotv",name:"GatoTV"},channels:gatotv.channels,programs:gatotv.programmes}); console.log("gatotv: "+gatotv.channels.length+" canales, "+gatotv.programmes.length+" programas"); } catch (e) { console.warn("GatoTV (fuente opcional): "+e.message); }
try {
  const programadorx = collectProgramadorX();
  const existingIds = new Set(results.flatMap(source => source.channels.map(channel => channel.id)));
  const collisions = programadorx.channels.filter(channel => existingIds.has(channel.id)).map(channel => channel.id);
  if (collisions.length) throw Error("IDs coincidentes con fuentes existentes: "+collisions.slice(0,20).join(", "));
  results.push({country:{code:"programadorx",name:"ProgramadorX"},channels:programadorx.channels,programs:programadorx.programmes});
  console.log("programadorx: "+programadorx.channels.length+" canales, "+programadorx.programmes.length+" programas (IDs originales)");
} catch (e) { console.warn("ProgramadorX (fuente opcional; se conserva el resto de la guía): "+e.message); }
await fs.mkdir("dist",{recursive:true});if(errors.length){await fs.writeFile("dist/source-errors.json",JSON.stringify(errors,null,2));throw Error("Se cancela la publicación: fallaron fuentes "+errors.map(x=>x.country).join(", "));}
const channels=results.flatMap(x=>x.channels),all=results.flatMap(x=>x.programs),seen=new Set(),programs=[];for(const p of all){const k=[p.channel,p.start,p.stop,p.title].join("|");if(!seen.has(k)){seen.add(k);programs.push(p);}}
const cx=channels.map(c=>'  <channel id="'+esc(c.id)+'">\n    <display-name>'+esc(c.name)+'</display-name>\n'+(c.number?'    <display-name>'+esc(c.number)+'</display-name>\n':"")+(c.call?'    <display-name>'+esc(c.call)+'</display-name>\n':"")+(c.icon?'    <icon src="'+esc(c.icon)+'" />\n':"")+'  </channel>').join("\n");
programs.sort((a,b)=>a.start.localeCompare(b.start)||a.channel.localeCompare(b.channel));const px=programs.map(p=>'  <programme start="'+p.start+'" stop="'+p.stop+'" channel="'+esc(p.channel)+'">\n    <title lang="es">'+esc(p.title)+'</title>\n'+(p.desc?'    <desc lang="es">'+esc(p.desc)+'</desc>\n':"")+'  </programme>').join("\n");
const groups=new Map();for(const p of programs){if(!groups.has(p.channel))groups.set(p.channel,[]);groups.get(p.channel).push(p);}let overlaps=0;for(const a of groups.values()){a.sort((x,y)=>x.start.localeCompare(y.start));let furthest=null;for(const p of a){if(furthest&&p.start<furthest.stop)overlaps++;if(!furthest||p.stop>furthest.stop)furthest=p;}}
const xml='<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE tv SYSTEM "xmltv.dtd">\n<tv generator-info-name="ottlat/pe" generator-info-url="https://github.com/ottlat/pe">\n'+cx+"\n"+px+"\n</tv>\n";
const report={generatedAt:new Date().toISOString(),window:{start:new Date(from*1000).toISOString(),end:new Date(to*1000).toISOString()},countries:results.map(r=>({code:r.country.code,name:r.country.name,channels:r.channels.length,programmes:r.programs.length,...(r.country.code==="dtv"?{fallback:Boolean(r.fallback)}:{})})),totalChannels:channels.length,totalProgrammes:programs.length,duplicatesRemoved:all.length-programs.length,overlappingProgrammes:overlaps};
if(!channels.length||!programs.length)throw Error("La guía quedó vacía; no se publica.");await fs.writeFile("dist/epg.xml",xml);await fs.writeFile("dist/epg.xml.gz",gzipSync(Buffer.from(xml)));await fs.writeFile("dist/validation.json",JSON.stringify(report,null,2));console.log("OK "+channels.length+" canales; "+programs.length+" programas; "+overlaps+" solapamientos.");
