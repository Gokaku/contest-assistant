"""Form-filling logic shared by the bookmarklet and the userscript.

Safety rules (enforced here, so both entry points get them):
- only visible, enabled, empty fields are filled – hidden or off-screen inputs are a classic
  trick to harvest autofill data and are always skipped
- passwords, files, checkboxes and radios are never touched (ticking the terms is your consent)
- fields covered by another element, or clipped away with CSS, count as hidden too
- the phone number and birth date are only filled into fields that are marked as required
- values are set with the native setter, no HTML is ever inserted into the page
"""
import json

FIELDS = ["salutation", "first_name", "last_name", "email", "street", "house_number", "postal_code", "city",
          "country", "phone", "birth_date"]

# function caFill(P) -> number of filled fields
FILL_FN = r"""function caFill(P){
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
function visible(el){
 if(el.closest('[hidden],[aria-hidden="true"],template'))return false;
 var r=el.getBoundingClientRect();
 if(r.width<8||r.height<8)return false;
 if(r.right<0||r.bottom+window.scrollY<0||r.left>document.documentElement.scrollWidth)return false;
 for(var e=el;e&&e.nodeType===1;e=e.parentElement){
  var cs=getComputedStyle(e);
  if(cs.display==='none'||cs.visibility==='hidden'||parseFloat(cs.opacity)<0.1)return false;
  if(cs.clipPath&&cs.clipPath!=='none')return false;
  if(cs.clip&&cs.clip!=='auto')return false;
  if(e!==el&&(cs.overflow==='hidden'||cs.overflow==='clip')){var pr=e.getBoundingClientRect();if(pr.width<8||pr.height<8)return false;}
 }
 // covered by something else? (checked where the field is on screen)
 var cx=r.left+r.width/2,cy=r.top+r.height/2;
 if(cx>=0&&cy>=0&&cx<innerWidth&&cy<innerHeight){
  var top=document.elementFromPoint(cx,cy);
  if(top&&top!==el&&!el.contains(top)&&!(top.tagName==='LABEL'&&(top.control===el||top.contains(el))))return false;
 }
 return true;}
function required(el,lab){return el.required||el.getAttribute('aria-required')==='true'||/\*|pflicht|required/.test(lab||'');}
function setV(el,v){
 var proto=el.tagName==='SELECT'?HTMLSelectElement.prototype:el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
 Object.getOwnPropertyDescriptor(proto,'value').set.call(el,v);
 el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
 el.style.outline='2px solid #2F6BFF';n++;done.push(el);}
function val(k,el){
 if(k==='street_nr')return [P.street,P.house_number].filter(Boolean).join(' ');
 if(k==='name')return [P.first_name,P.last_name].filter(Boolean).join(' ');
 if(k==='birth_date'&&P.birth_date){var d=P.birth_date.split('-');return el.type==='date'?P.birth_date:d[2]+'.'+d[1]+'.'+d[0];}
 return P[k]||'';}
var n=0,doc=document,done=[];caFill.last=done;
doc.querySelectorAll('input,select,textarea').forEach(function(el){
 var t=(el.type||'').toLowerCase();
 if(['hidden','checkbox','radio','submit','button','password','file','image','reset','search','range','color'].indexOf(t)>=0||el.disabled||el.readOnly)return;
 if(el.tagName!=='SELECT'&&el.value)return;
 if(!visible(el))return;
 var lab='';
 if(el.id){var l=doc.querySelector('label[for="'+CSS.escape(el.id)+'"]');if(l)lab=l.textContent;}
 if(!lab&&el.closest('label'))lab=el.closest('label').textContent;
 var key=norm([el.name,el.id,el.placeholder,el.getAttribute('autocomplete'),el.getAttribute('aria-label'),lab].join(' '));
 if(t==='email'){var e=val('email');if(e)setV(el,e);return;}
 for(var i=0;i<R.length;i++){if(R[i][1].test(key)){var k=R[i][0];
  if((k==='phone'||k==='birth_date')&&!required(el,lab))return;
  var v=val(k,el);if(!v)return;
  if(el.tagName==='SELECT'){var nv=norm(v);for(var j=0;j<el.options.length;j++){var o=el.options[j];
   if(norm(o.text).trim()===nv||norm(o.value)===nv||(nv.length>2&&norm(o.text).indexOf(nv)===0)){setV(el,o.value);break;}}}
  else setV(el,v);return;}}
});
return n;}"""

# function caBar(text) – a small Onyx-style message at the bottom of the page (textContent only)
BAR_FN = r"""function caBar(text){
 var old=document.getElementById('contest-assistant-bar');if(old)old.remove();
 var b=document.createElement('div');b.id='contest-assistant-bar';b.textContent=text;
 b.style.cssText='position:fixed;z-index:2147483647;left:12px;right:12px;bottom:12px;padding:14px 18px;background:#1C1C1E;color:#fff;font:600 15px/1.4 Manrope,Inter,system-ui,sans-serif;border-radius:16px;pointer-events:none';
 (document.body||document.documentElement).appendChild(b);setTimeout(function(){b.remove();},7000);}"""


def profile(cfg):
    return {k: (cfg.get(k) or "").strip() for k in FIELDS}


def profile_json(cfg):
    # </script> can't appear: json.dumps escapes nothing dangerous here, but keep "<" out anyway
    return json.dumps(profile(cfg), ensure_ascii=False).replace("<", "\\u003c")
