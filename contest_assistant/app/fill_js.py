"""Form-filling logic shared by the bookmarklet and the userscript.

Safety rules (enforced here, so both entry points get them):
- only visible, enabled, empty fields are filled – hidden or off-screen inputs are a classic
  trick to harvest autofill data and are always skipped
- passwords, files, checkboxes and radios are never touched (ticking the terms is your consent)
- fields covered by another element, or clipped away with CSS, count as hidden too
- the phone number and birth date are only filled into fields that are marked as required
- what gets filled can be limited by tier (core / address / personal); the userscript fills only the core
  tier on its own and the rest after you tap a button
- values are set with the native setter, no HTML is ever inserted into the page
"""
import json

FIELDS = ["salutation", "first_name", "last_name", "email", "street", "house_number", "postal_code", "city",
          "country", "phone", "birth_date"]

# function caFill(P, allow) -> number of filled fields; caFill.last = elements, caFill.kinds = what was filled
# allow: {core:1, address:1, personal:1}. core = salutation, names, email; address = street … country;
# personal = phone and birth date (only into required fields, even when allowed)
FILL_FN = r"""function caFill(P,allow){
allow=allow||{core:1,address:1,personal:1};
var TIER={salutation:'core',first_name:'core',last_name:'core',name:'core',email:'core',
 street:'address',street_nr:'address',house_number:'address',postal_code:'address',city:'address',country:'address',
 phone:'personal',birth_date:'personal'};
var LABEL={salutation:'salutation',first_name:'first name',last_name:'last name',name:'name',email:'email',street:'street',
 street_nr:'street',house_number:'house number',postal_code:'postal code',city:'city',country:'country',phone:'phone',birth_date:'birth date'};
function norm(s){return (s||'').toLowerCase().replace(/ä/g,'ae').replace(/ö/g,'oe').replace(/ü/g,'ue').replace(/ß/g,'ss');}
function w(re){return new RegExp('(^|[^a-z])('+re+')([^a-z]|$)');}
var R=[
 ['email',/e-?mail/],
 ['first_name',/vorname|first.?name|given.?name|fname/],
 ['last_name',/nachname|last.?name|family.?name|surname|lname|familienname/],
 ['street_nr',/strasse.{0,12}(haus|nr)/],
 ['house_number',/hausnummer|hausnr|house.?n|street.?n|(^|[^a-z])nr([^a-z]|$)/],
 ['street',/strasse|street|address.?line|anschrift|adresse|address/],
 ['postal_code',/plz|postleitzahl|zip|postal|postcode/],
 ['city',w('ort|stadt|city|wohnort|town|locality')],
 ['country',w('land|country')],
 ['phone',/telefon|phone|handy|mobil|(^|[^a-z])tel([^a-z]|$)/],
 ['birth_date',/geburt|birth|(^|[^a-z])dob([^a-z]|$)/],
 ['salutation',/anrede|salutation|title|geschlecht|gender/],
 ['name',w('name|fullname|full.?name|ihr name|dein name')]
];
function transparent(c){c=String(c||'');return c==='transparent'||/rgba\([^)]*,\s*0(\.0+)?\)$/.test(c);}
function visible(el){
 if(el.closest('[hidden],[aria-hidden="true"],template'))return false;
 var r=el.getBoundingClientRect();
 if(r.width<8||r.height<8)return false;
 var de=document.documentElement,top=r.top+window.scrollY,left=r.left+window.scrollX;
 if(r.right<0||top+r.height<0||left>de.scrollWidth||top>Math.max(de.scrollHeight,document.body?document.body.scrollHeight:0))return false;
 var cs0=getComputedStyle(el);
 // text, background and border all invisible: a field you can't see
 if(transparent(cs0.color)&&transparent(cs0.backgroundColor)&&(transparent(cs0.borderTopColor)||parseFloat(cs0.borderTopWidth)===0))return false;
 for(var e=el;e&&e.nodeType===1;e=e.parentElement){
  var cs=getComputedStyle(e);
  if(cs.display==='none'||cs.visibility==='hidden'||parseFloat(cs.opacity)<0.1)return false;
  if(cs.clipPath&&cs.clipPath!=='none')return false;
  if(cs.clip&&cs.clip!=='auto')return false;
  if(cs.filter&&/opacity\(\s*0*(\.0*)?(%|\))|opacity\(\s*0?\.0\d/.test(cs.filter))return false;
  if(e!==el&&(cs.overflow==='hidden'||cs.overflow==='clip')){var pr=e.getBoundingClientRect();if(pr.width<8||pr.height<8)return false;}
 }
 // covered by something else? (checked where the field is on screen)
 var cx=r.left+r.width/2,cy=r.top+r.height/2;
 if(cx>=0&&cy>=0&&cx<innerWidth&&cy<innerHeight){
  var top2=document.elementFromPoint(cx,cy);
  var ours=(typeof caBarHost!=='undefined'&&caBarHost&&top2===caBarHost);
  if(top2&&!ours&&top2!==el&&!el.contains(top2)&&!(top2.tagName==='LABEL'&&(top2.control===el||top2.contains(el))))return false;
 }
 return true;}
function required(el,lab){return el.required||el.getAttribute('aria-required')==='true'||/\*|pflicht|required/.test(lab||'');}
var done=[],kinds=[];caFill.last=done;caFill.kinds=kinds;
function setV(el,v,k){
 var proto=el.tagName==='SELECT'?HTMLSelectElement.prototype:el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
 Object.getOwnPropertyDescriptor(proto,'value').set.call(el,v);
 el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
 el.style.outline='2px solid #2F6BFF';n++;done.push(el);if(kinds.indexOf(LABEL[k])<0)kinds.push(LABEL[k]);}
function val(k,el){
 if(k==='street_nr')return [P.street,P.house_number].filter(Boolean).join(' ');
 if(k==='name')return [P.first_name,P.last_name].filter(Boolean).join(' ');
 if(k==='birth_date'&&P.birth_date){var d=P.birth_date.split('-');return el.type==='date'?P.birth_date:d[2]+'.'+d[1]+'.'+d[0];}
 return Object.prototype.hasOwnProperty.call(P,k)?(P[k]||''):'';}
var n=0,doc=document;
doc.querySelectorAll('input,select,textarea').forEach(function(el){
 var t=(el.type||'').toLowerCase();
 if(['hidden','checkbox','radio','submit','button','password','file','image','reset','search','range','color'].indexOf(t)>=0||el.disabled||el.readOnly)return;
 if(el.tagName!=='SELECT'&&el.value)return;
 if(!visible(el))return;
 var lab='';
 if(el.id){var l=doc.querySelector('label[for="'+CSS.escape(el.id)+'"]');if(l)lab=l.textContent;}
 if(!lab&&el.closest('label'))lab=el.closest('label').textContent;
 var key=norm([el.name,el.id,el.placeholder,el.getAttribute('autocomplete'),el.getAttribute('aria-label'),lab].join(' '));
 var k=null;
 if(t==='email')k='email';
 else for(var i=0;i<R.length;i++){if(R[i][1].test(key)){k=R[i][0];break;}}
 if(!k||!allow[TIER[k]])return;
 if((k==='phone'||k==='birth_date')&&!required(el,lab))return;
 var v=val(k,el);if(!v)return;
 if(el.tagName==='SELECT'){var nv=norm(v);for(var j=0;j<el.options.length;j++){var o=el.options[j];
  if(norm(o.text).trim()===nv||norm(o.value)===nv||(nv.length>2&&norm(o.text).indexOf(nv)===0)){setV(el,o.value,k);break;}}}
 else setV(el,v,k);
});
return n;}"""

# function caBar(text, buttons) – a small Onyx-style bar at the bottom of the page. Text via textContent only.
# Buttons only react to real taps (event.isTrusted), so the page can't press them for you.
BAR_FN = r"""var caBarHost=null;
function caBar(text,buttons){
 if(caBarHost)caBarHost.remove();
 var host=document.createElement('div');caBarHost=host;
 host.id='contest-assistant-bar';
 var has=buttons&&buttons.length;
 host.style.cssText='position:fixed;z-index:2147483647;left:12px;right:12px;bottom:12px;'+(has?'':'pointer-events:none');
 var root=host.attachShadow?host.attachShadow({mode:'open'}):host;
 var box=document.createElement('div');
 box.style.cssText='padding:14px 18px;background:#1C1C1E;color:#fff;font:600 15px/1.4 Manrope,Inter,system-ui,sans-serif;border-radius:16px';
 var p=document.createElement('div');p.textContent=text;box.appendChild(p);
 (buttons||[]).forEach(function(b){
  var btn=document.createElement('button');btn.textContent=b.label;
  btn.style.cssText='margin:10px 8px 0 0;padding:8px 14px;border-radius:999px;border:1.5px solid #2F6BFF;background:transparent;color:#fff;font:700 14px system-ui,sans-serif;cursor:pointer';
  btn.addEventListener('click',function(e){if(!e.isTrusted)return;e.preventDefault();e.stopPropagation();b.run();});
  box.appendChild(btn);});
 root.appendChild(box);(document.body||document.documentElement).appendChild(host);
 if(!has)setTimeout(function(){if(caBarHost===host){host.remove();caBarHost=null;}},7000);
}"""


def profile(cfg):
    return {k: (cfg.get(k) or "").strip() for k in FIELDS}


def profile_json(cfg):
    # </script> can't appear: json.dumps escapes nothing dangerous here, but keep "<" out anyway
    return json.dumps(profile(cfg), ensure_ascii=False).replace("<", "\\u003c")
