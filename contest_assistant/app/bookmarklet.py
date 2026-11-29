"""Builds the fill-in bookmarklet. It only pre-fills fields – you solve the captcha,
accept the terms and submit yourself."""
import json

FIELDS = ["salutation", "first_name", "last_name", "email", "street", "house_number", "postal_code", "city",
          "country", "phone", "birth_date"]

JS = r"""(function(){
var P=__PROFILE__;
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
function setV(el,v){
 var proto=el.tagName==='SELECT'?HTMLSelectElement.prototype:el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
 Object.getOwnPropertyDescriptor(proto,'value').set.call(el,v);
 el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));
 el.style.outline='2px solid #22c55e';n++;}
function val(k,el){
 if(k==='street_nr')return [P.street,P.house_number].filter(Boolean).join(' ');
 if(k==='name')return [P.first_name,P.last_name].filter(Boolean).join(' ');
 if(k==='birth_date'&&P.birth_date){var d=P.birth_date.split('-');return el.type==='date'?P.birth_date:d[2]+'.'+d[1]+'.'+d[0];}
 return P[k]||'';}
var n=0,doc=document;
doc.querySelectorAll('input,select,textarea').forEach(function(el){
 var t=(el.type||'').toLowerCase();
 if(['hidden','checkbox','radio','submit','button','password','file','image','reset'].indexOf(t)>=0||el.disabled||el.readOnly)return;
 if(el.tagName!=='SELECT'&&el.value)return;
 var lab='';
 if(el.id){var l=doc.querySelector('label[for="'+CSS.escape(el.id)+'"]');if(l)lab=l.textContent;}
 if(!lab&&el.closest('label'))lab=el.closest('label').textContent;
 var key=norm([el.name,el.id,el.placeholder,el.getAttribute('autocomplete'),el.getAttribute('aria-label'),lab].join(' '));
 if(t==='email'){var e=val('email');if(e)setV(el,e);return;}
 for(var i=0;i<R.length;i++){if(R[i][1].test(key)){var k=R[i][0],v=val(k,el);if(!v)return;
  if(el.tagName==='SELECT'){var nv=norm(v);for(var j=0;j<el.options.length;j++){var o=el.options[j];
   if(norm(o.text).trim()===nv||norm(o.value)===nv||(nv.length>2&&norm(o.text).indexOf(nv)===0)){setV(el,o.value);break;}}}
  else setV(el,v);return;}}
});
var b=doc.createElement('div');
b.textContent='✅ '+n+' fields filled. Check them, solve the captcha, accept the terms yourself, then submit.';
b.style.cssText='position:fixed;z-index:2147483647;left:12px;right:12px;bottom:12px;padding:12px 16px;background:#111827;color:#fff;font:15px/1.4 system-ui,sans-serif;border-radius:10px;box-shadow:0 4px 20px rgba(0,0,0,.4)';
doc.body.appendChild(b);setTimeout(function(){b.remove();},7000);
})();"""


def build(cfg):
    profile = {k: (cfg.get(k) or "").strip() for k in FIELDS}
    return JS.replace("__PROFILE__", json.dumps(profile, ensure_ascii=False))
