"""Builds the Tampermonkey userscript.

What it does
- On a giveaway you open with "Open giveaway" in the add-on, it fills your name and email as soon as the page
  loads. Address, phone and birth date follow only when you tap "Fill address" in the bar.
- When you submit, it tells the add-on, which marks the ticket as entered (daily giveaways: done for today).

Safety rules
- The script asks for an isolated context (@sandbox JavaScript / @inject-into content). Automatic filling only
  runs if the script manager confirms it really is isolated from the page (GM_info). In page mode a website
  could tamper with the script's JavaScript, so then nothing is filled automatically.
- Automatic filling only happens in a tab opened from the add-on: marker "#ca=<id>~<host>~<expiry>~<signature>",
  signed with a key only the add-on and this script know, valid for 2 hours, only on that exact host (www.
  ignored), only over HTTPS and only for giveaways that passed the legit check.
- Only visible, empty fields are filled (fill_js.py). Checkboxes, captchas and the submit button are yours.
- Buttons in the bar and the submit detection only react to real taps (event.isTrusted).
- Reports never contain the key. They are signed (HMAC with time and a one-time number), and are only sent
  after the add-on has proven it knows the key – a device that just happens to have your home IP in a café
  gets nothing.
"""
import json
import re

from fill_js import BAR_FN, FILL_FN, profile_json

VERSION = "1.6.2"
HOST_RE = re.compile(r"^[A-Za-z0-9.-]{1,253}$|^\[[0-9A-Fa-f:]+\]$")

TEMPLATE = r"""// ==UserScript==
// @name         Contest Assistant – auto-fill
// @namespace    https://github.com/Gokaku/contest-assistant
// @version      __VERSION__
// @description  Fills giveaways you open from Contest Assistant and marks them as entered when you submit. Never fills anything on other pages.
// @match        *://*/*
// @run-at       document-start
// @noframes
// @sandbox      JavaScript
// @inject-into  content
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_getTab
// @grant        GM_saveTab
// @grant        GM_registerMenuCommand
// @grant        GM_info
// @connect      __CONNECT__
// ==/UserScript==
(function(){
'use strict';
var P=__PROFILE__;
var REPORT=__REPORT__;      // http://<home address>:8098
var REPORT_KEY=__TOKEN__;   // signs reports, never sent
var SIGN_KEY=__SIGN_KEY__;  // checks the marker, never sent
var HTTPS_ONLY=__HTTPS_ONLY__;
var RETRY=5*60*1000;        // retry queued reports at most every 5 minutes
// our own references, taken before any page script runs
var SUBTLE=(typeof crypto!=='undefined'&&crypto.subtle)||null, TE=TextEncoder, B64=btoa, JS=JSON.stringify, JP=JSON.parse;
var HAS=Object.prototype.hasOwnProperty, RAND=crypto.getRandomValues.bind(crypto);
__BAR_FN__
__FILL_FN__
function host(h){return String(h||'').toLowerCase().replace(/\.$/,'').replace(/^www\./,'');}
function own(o,k){return o&&typeof o==='object'&&HAS.call(o,k)?o[k]:undefined;}

// Is the script really isolated from the page? Only then can't the page tamper with it.
function isolated(){
  try{
    var gi=(typeof GM_info!=='undefined')?GM_info:null;
    if(!gi)return false;
    if(own(gi,'sandboxMode'))return own(gi,'sandboxMode')!=='raw';
    if(own(gi,'injectInto'))return own(gi,'injectInto')==='content';
  }catch(e){}
  return false;
}

function b64url(buf,len){var b=new Uint8Array(buf),s='';for(var i=0;i<(len||b.length);i++)s+=String.fromCharCode(b[i]);
  return B64(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');}
function hmac(key,msg){
  if(!SUBTLE)return Promise.reject(new Error('no crypto'));
  var enc=new TE();
  return SUBTLE.importKey('raw',enc.encode(key),{name:'HMAC',hash:'SHA-256'},false,['sign'])
    .then(function(k){return SUBTLE.sign('HMAC',k,enc.encode(msg));});
}
function nonce(){var a=new Uint8Array(16);RAND(a);return b64url(a.buffer);}

function readMarker(){
  var re=/(^#|&)ca=(\d+)~([a-z0-9.-]+)~(\d{9,11})~([A-Za-z0-9_-]{16})/i;
  var m=re.exec(location.hash);
  if(!m)return null;
  var rest=location.hash.replace(re,'$1').replace(/^#&/,'#');
  if(rest==='#')rest='';
  try{history.replaceState(history.state,'',location.pathname+location.search+rest);}catch(e){}
  return {id:+m[2],dom:m[3].toLowerCase(),exp:+m[4],sig:m[5]};
}
function verify(mk,cb){
  if(mk.exp*1000<Date.now()){cb(false);return;}           // older than 2 hours
  hmac(SIGN_KEY,mk.id+'~'+mk.dom+'~'+mk.exp).then(function(buf){cb(b64url(buf,12)===mk.sig);},function(){cb(false);});
}
function tabGet(cb){if(typeof GM_getTab==='function')GM_getTab(function(t){cb(t&&typeof t==='object'?t:{});});else cb({});}
function tabSave(t){if(typeof GM_saveTab==='function')GM_saveTab(t);}
function onReady(fn){if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',fn,{once:true});else fn();}

// --- reports to the add-on ---------------------------------------------------------
// 1) the add-on proves it knows the key, 2) the reports are sent signed – the key itself never travels
var flushing=false;
function flush(force,cb){
  var q=GM_getValue('queue',[]);
  if(!Array.isArray(q)||!q.length||flushing){cb&&cb(null);return;}
  if(!force&&Date.now()-GM_getValue('lastTry',0)<RETRY){cb&&cb(null);return;}
  flushing=true;GM_setValue('lastTry',Date.now());
  var done=function(r){flushing=false;cb&&cb(r);};
  var c=nonce();
  GM_xmlhttpRequest({method:'GET',url:REPORT+'/ping?c='+c,anonymous:true,timeout:6000,
    onload:function(r){
      var proof='';try{proof=String(own(JP(r.responseText),'proof')||'');}catch(e){}
      hmac(REPORT_KEY,'ping:'+c).then(function(buf){
        if(r.status!==200||b64url(buf)!==proof){done(false);return;}   // not our add-on: send nothing
        var payload=JS(q),ts=Date.now(),n=nonce();
        hmac(REPORT_KEY,ts+'.'+n+'.'+payload).then(function(mac){
          GM_xmlhttpRequest({method:'POST',url:REPORT+'/report',anonymous:true,timeout:8000,
            headers:{'Content-Type':'application/json'},
            data:JS({payload:payload,ts:ts,nonce:n,mac:b64url(mac)}),
            onload:function(r2){
              if(r2.status===200){GM_setValue('queue',GM_getValue('queue',[]).slice(q.length));done(true);}
              else if(r2.status===403){GM_setValue('queue',[]);done('key');}
              else done(false);},
            onerror:function(){done(false);},ontimeout:function(){done(false);}});
        },function(){done(false);});
      },function(){done(false);});
    },
    onerror:function(){done(false);},ontimeout:function(){done(false);}});
}
function report(id){
  var q=GM_getValue('queue',[]);if(!Array.isArray(q))q=[];
  q.push({id:id||null,url:location.origin+location.pathname,at:Date.now()});
  GM_setValue('queue',q.slice(-50));
  caBar('Saving your entry …');
  flush(true,function(ok){
    caBar(ok==='key'?'Contest Assistant has a new key. Install the script again from Setup.'
      :ok?'✓ Marked as entered in Contest Assistant.':'Entry saved. It syncs with Contest Assistant when you’re back home.');
  });
}

// --- watch for the submit (real taps only) --------------------------------------------
var filled=0,sent=false,filledEls=[];
function addFilled(){(caFill.last||[]).forEach(function(el){if(filledEls.indexOf(el)<0)filledEls.push(el);});}
var SUBMIT=/teilnehm|absenden|abschicken|mitmachen|gewinnen|senden|eintragen|submit|enter|participate|join/;
function watchSubmit(id){
  function done(){if(sent||filled===0)return;sent=true;setTimeout(function(){report(id);},400);}
  document.addEventListener('submit',function(e){if(e.isTrusted)done();},true);
  document.addEventListener('click',function(e){
    if(!e.isTrusted)return;
    var b=e.target&&e.target.closest&&e.target.closest('button,input[type=submit],input[type=button],[role=button]');
    if(!b||(caBarHost&&caBarHost.contains(b)))return;
    if(!SUBMIT.test(String(b.textContent||b.value||'').toLowerCase()))return;
    // only the button of the form we filled counts – a "Jetzt teilnehmen" that just opens the form doesn't
    var f=b.closest('form');
    var after=filledEls.some(function(el){return el.isConnected&&(el.compareDocumentPosition(b)&Node.DOCUMENT_POSITION_FOLLOWING);});
    if(f?filledEls.some(function(el){return f.contains(el);}):after)done();
  },true);
}

// --- filling --------------------------------------------------------------------------
function fillStep(allow){var n=caFill(P,allow);addFilled();filled+=n;return n;}
// The page can draw over our bar ("Continue" on top of "Fill address"), but not over the browser's own
// dialog – so address and phone are only filled after the browser asks with the real site name.
var ASK=window.confirm;
function sure(what){return ASK.call(window,'Contest Assistant: fill your '+what+' into\n\n'+location.hostname+'\n\nOnly if you trust this giveaway.');}
function offerMore(){
  var kinds=caFill.kinds?caFill.kinds.slice():[];
  caBar((filled?'✓ Filled: '+kinds.join(', ')+'. ':'')+'Tick the boxes yourself, solve the captcha, then submit.',
    [{label:'Fill address',run:function(){if(!sure('address'))return;var n=fillStep({address:1});
        caBar(n?'✓ Address filled. Check it, then submit.':'No empty address fields found.',
          [{label:'Fill phone & birth date (required fields only)',run:function(){
             if(!sure('phone number and birth date'))return;
             var m=fillStep({personal:1});caBar(m?'✓ Filled. Check everything, then submit.':'No required phone or birth date fields.');}}]);}},
     {label:'Close',run:function(){if(caBarHost){caBarHost.remove();caBarHost=null;}}}]);
}
function autoFill(){
  var tries=0,shown=0;
  (function step(){
    fillStep({core:1});
    if(filled>shown){shown=filled;offerMore();}      // forms that appear late are filled when they show up
    if(++tries<12&&!sent)setTimeout(step,1000);
  })();
}

// --- start ----------------------------------------------------------------------------
var marker=readMarker();
// Page mode: the page can replace browser functions the script uses later (encoding, crypto, network).
// So the script never touches its keys there – no marker check, no reports. Only the menu fill, on request.
if(!isolated()){
  if(marker)onReady(function(){caBar('Contest Assistant: auto-fill is off because the script runs in page mode. Use Firefox with Tampermonkey, or the bookmark.');});
  GM_registerMenuCommand('Fill in this form',function(){
    if(!sure('name, email and address'))return;
    var n=caFill(P,{core:1,address:1});
    caBar(n?('✓ Filled: '+caFill.kinds.join(', ')+'. Tap "Entered" in Contest Assistant after you submit.'):'No matching empty fields found.');
  });
  return;
}
function start(fresh){tabGet(function(tab){
  if(fresh){tab.ca={id:fresh.id,dom:fresh.dom,exp:fresh.exp};tabSave(tab);}
  var ca=own(tab,'ca');
  var ok=!!ca&&typeof own(ca,'id')==='number'&&typeof own(ca,'dom')==='string'&&typeof own(ca,'exp')==='number'
    &&own(ca,'exp')*1000>Date.now()&&host(location.hostname)===own(ca,'dom')&&(!HTTPS_ONLY||location.protocol==='https:');
  onReady(function(){
    flush(false);
    if(ok){watchSubmit(own(ca,'id'));autoFill();}
  });
  GM_registerMenuCommand('Fill in this form',function(){
    if(!sure('name, email and address'))return;
    var n=fillStep({core:1,address:1});
    caBar(n?('✓ Filled: '+caFill.kinds.join(', ')+'. Tick the boxes yourself, solve the captcha, then submit.'):'No matching empty fields found.');
    if(n&&!ok)watchSubmit(null);
  });
});}
if(marker)verify(marker,function(v){start(v?marker:null);});
else start(null);
})();
"""


def valid_host(host):
    return bool(host) and bool(HOST_RE.match(host))


def build(cfg, report_base, token, connect_host, https_only=True, sign_key=None):
    """report_base like http://192.168.1.5:8098; connect_host is the bare host for @connect."""
    if not valid_host(connect_host):
        raise ValueError("invalid host")
    return (TEMPLATE
            .replace("__VERSION__", VERSION)
            .replace("__CONNECT__", connect_host)
            .replace("__REPORT__", json.dumps(report_base.rstrip("/")))
            .replace("__TOKEN__", json.dumps(token))
            .replace("__SIGN_KEY__", json.dumps(sign_key or token))
            .replace("__HTTPS_ONLY__", "true" if https_only else "false")
            .replace("__FILL_FN__", FILL_FN)
            .replace("__BAR_FN__", BAR_FN)
            .replace("__PROFILE__", profile_json(cfg)))  # last: user text can't hit a placeholder
