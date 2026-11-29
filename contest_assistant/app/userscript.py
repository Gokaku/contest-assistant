"""Builds the Tampermonkey userscript.

What it does
- On a giveaway you open with "Open giveaway" in the add-on, it fills the form as soon as the page loads.
- When you submit, it tells the add-on, which marks the ticket as entered (daily giveaways: done for today).

Safety rules
- Automatic filling only happens in a tab opened from the add-on (marker "#ca=<id>~<host>~<signature>",
  signed with your secret key so no website can forge it), only on that
  giveaway's own host (exact match, "www." ignored), only over HTTPS and only for giveaways that passed the legit check (the add-on
  doesn't add the marker otherwise). A redirect to another site gets nothing.
- The marker is removed from the address bar right away and kept in Tampermonkey's private tab storage,
  never in the page's own storage.
- Only visible, empty fields are filled (see fill_js.py); checkboxes, captchas and the submit button are
  always left to you.
- The script runs in Tampermonkey's sandbox (@grant), so the page can't read your details or the key.
- Reports contain only the ticket number, the page address without parameters and the time, and go to your
  add-on with a secret key. If the add-on can't be reached (you're not at home), they wait and are sent later.
"""
import json
import re

from fill_js import BAR_FN, FILL_FN, profile_json

VERSION = "1.3.2"
HOST_RE = re.compile(r"^[A-Za-z0-9.-]{1,253}$|^\[[0-9A-Fa-f:]+\]$")

TEMPLATE = r"""// ==UserScript==
// @name         Contest Assistant – auto-fill
// @namespace    https://github.com/Gokaku/contest-assistant
// @version      __VERSION__
// @description  Fills giveaways you open from Contest Assistant and marks them as entered when you submit. Never fills anything on other pages.
// @match        *://*/*
// @run-at       document-start
// @noframes
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_getTab
// @grant        GM_saveTab
// @grant        GM_registerMenuCommand
// @connect      __CONNECT__
// ==/UserScript==
(function(){
'use strict';
var P=__PROFILE__;
var REPORT=__REPORT__;
var TOKEN=__TOKEN__;        // sent with reports
var SIGN_KEY=__SIGN_KEY__;  // checks the marker, never leaves this script
var HTTPS_ONLY=__HTTPS_ONLY__;
var MAX_AGE=2*60*60*1000;      // a tab stays linked to its giveaway for 2 hours
var RETRY=5*60*1000;           // retry sending queued reports at most every 5 minutes
__FILL_FN__
__BAR_FN__
function host(h){return String(h||'').toLowerCase().replace(/\.$/,'').replace(/^www\./,'');}

// keep our own references before any page script can run and replace them
var SUBTLE=(typeof crypto!=='undefined'&&crypto.subtle)||null, TE=TextEncoder, B64=btoa;
function readMarker(){
  var re=/(^#|&)ca=(\d+)~([a-z0-9.-]+)~([A-Za-z0-9_-]{16})/i;
  var m=re.exec(location.hash);
  if(!m)return null;
  var rest=location.hash.replace(re,'$1').replace(/^#&/,'#');
  if(rest==='#')rest='';
  try{history.replaceState(history.state,'',location.pathname+location.search+rest);}catch(e){}
  return {id:+m[2],dom:m[3].toLowerCase(),sig:m[4],at:Date.now()};
}
// the marker must be signed with your secret key – a website can't forge one for itself
function verify(mk,cb){
  if(!SUBTLE){cb(false);return;}
  var enc=new TE();
  SUBTLE.importKey('raw',enc.encode(SIGN_KEY),{name:'HMAC',hash:'SHA-256'},false,['sign'])
    .then(function(k){return SUBTLE.sign('HMAC',k,enc.encode(mk.id+'~'+mk.dom));})
    .then(function(buf){
      var b=new Uint8Array(buf),s='';for(var i=0;i<12;i++)s+=String.fromCharCode(b[i]);
      cb(B64(s).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')===mk.sig);
    },function(){cb(false);});
}
function tabGet(cb){if(typeof GM_getTab==='function')GM_getTab(function(t){cb(t||{});});else cb({});}
function tabSave(t){if(typeof GM_saveTab==='function')GM_saveTab(t);}
function onReady(fn){if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',fn,{once:true});else fn();}

// --- reports to the add-on --------------------------------------------------------
var flushing=false;
function flush(force,cb){
  var q=GM_getValue('queue',[]);
  if(!q.length||flushing){cb&&cb(null);return;}
  var last=GM_getValue('lastTry',0);
  if(!force&&Date.now()-last<RETRY){cb&&cb(null);return;}
  flushing=true;GM_setValue('lastTry',Date.now());
  GM_xmlhttpRequest({method:'POST',url:REPORT,anonymous:true,timeout:8000,
    headers:{'Content-Type':'application/json'},data:JSON.stringify({token:TOKEN,reports:q}),
    onload:function(r){flushing=false;
      if(r.status===200){GM_setValue('queue',GM_getValue('queue',[]).slice(q.length));cb&&cb(true);}
      else if(r.status===403){GM_setValue('queue',[]);GM_setValue('badKey',true);cb&&cb('key');}
      else cb&&cb(false);},
    onerror:function(){flushing=false;cb&&cb(false);},
    ontimeout:function(){flushing=false;cb&&cb(false);}});
}
function report(id){
  var q=GM_getValue('queue',[]);
  q.push({id:id||null,url:location.origin+location.pathname,at:Date.now()});
  GM_setValue('queue',q.slice(-50));
  caBar('Saving your entry …');
  flush(true,function(ok){
    caBar(ok==='key'?'Contest Assistant has a new key. Install the script again from Setup.'
      :ok?'✓ Marked as entered in Contest Assistant.':'Entry saved. It syncs with Contest Assistant when you’re back home.');
  });
}

// --- watch for the submit -----------------------------------------------------------
var filled=0,sent=false,filledEls=[];
function addFilled(){(caFill.last||[]).forEach(function(el){if(filledEls.indexOf(el)<0)filledEls.push(el);});}
var SUBMIT=/teilnehm|absenden|abschicken|mitmachen|gewinnen|senden|eintragen|submit|enter|participate|join/;
function watchSubmit(id){
  function done(){if(sent||filled===0)return;sent=true;setTimeout(function(){report(id);},400);}
  document.addEventListener('submit',done,true);
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest&&e.target.closest('button,input[type=submit],input[type=button],[role=button]');
    if(!b)return;
    if(!SUBMIT.test(String(b.textContent||b.value||'').toLowerCase()))return;
    // only the button of the form we filled counts – a "Jetzt teilnehmen" that just opens the form doesn't
    var f=b.closest('form');
    // without a <form>: the button must come after the filled fields, like a submit button does
    var after=filledEls.some(function(el){return el.isConnected&&(el.compareDocumentPosition(b)&Node.DOCUMENT_POSITION_FOLLOWING);});
    if(f?filledEls.some(function(el){return f.contains(el);}):after)done();
  },true);
}
function fillLoop(){
  var tries=0;
  (function step(){
    var n=caFill(P);addFilled();
    if(n>0){filled+=n;caBar('✓ '+filled+' fields filled. Tick the boxes yourself, solve the captcha, then submit.');}
    if(++tries<12&&!sent)setTimeout(step,1000);
  })();
}

// --- start ----------------------------------------------------------------------------
var marker=readMarker();
function start(fresh){tabGet(function(tab){
  if(fresh){tab.ca=fresh;tabSave(tab);}
  var ca=tab.ca&&Date.now()-tab.ca.at<MAX_AGE?tab.ca:null;
  var trusted=!!ca&&host(location.hostname)===ca.dom&&(!HTTPS_ONLY||location.protocol==='https:');
  onReady(function(){
    flush(false);
    if(trusted){watchSubmit(ca.id);fillLoop();}
  });
  GM_registerMenuCommand('Fill in this form',function(){
    if(!trusted&&!confirm('Fill your details into '+location.hostname+'?\nOnly do this on giveaways you trust.'))return;
    var n=caFill(P);addFilled();filled+=n;
    caBar(n?('✓ '+n+' fields filled. Tick the boxes yourself, solve the captcha, then submit.'):'No matching empty fields found.');
    if(n&&!trusted)watchSubmit(null);
  });
});}
if(marker)verify(marker,function(ok){start(ok?{id:marker.id,dom:marker.dom,at:marker.at}:null);});
else start(null);
})();
"""


def valid_host(host):
    return bool(host) and bool(HOST_RE.match(host))


def build(cfg, report_url, token, connect_host, https_only=True, sign_key=None):
    """report_url like http://192.168.1.5:8098/report; connect_host is the bare host for @connect."""
    if not valid_host(connect_host):
        raise ValueError("invalid host")
    return (TEMPLATE
            .replace("__VERSION__", VERSION)
            .replace("__CONNECT__", connect_host)
            .replace("__REPORT__", json.dumps(report_url))
            .replace("__TOKEN__", json.dumps(token))
            .replace("__SIGN_KEY__", json.dumps(sign_key or token))
            .replace("__HTTPS_ONLY__", "true" if https_only else "false")
            .replace("__FILL_FN__", FILL_FN)
            .replace("__BAR_FN__", BAR_FN)
            .replace("__PROFILE__", profile_json(cfg)))  # last: user text can't hit a placeholder
