"""Builds the fill-in bookmarklet. It only pre-fills fields – you solve the captcha,
accept the terms and submit yourself. You tap it yourself, so it works on any page you choose."""
from fill_js import BAR_FN, FILL_FN, profile_json

JS = "(function(){var P=__PROFILE__;" + BAR_FN + FILL_FN + r"""
var n=caFill(P,{core:1,address:1,personal:1});
caBar(n?('✅ '+n+' fields filled ('+caFill.kinds.join(', ')+'). Check them, solve the captcha, accept the terms yourself, then submit.')
       :'No matching empty fields found on this page.');
})();"""


def build(cfg):
    return JS.replace("__PROFILE__", profile_json(cfg))
