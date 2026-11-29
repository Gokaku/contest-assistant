"""Registrable domain ("eTLD+1") using the Public Suffix List.

"Last two labels" would treat attacker.co.uk and brand.co.uk as the same domain, or every site on a shared
host (xyz.wixsite.com, abc.blogspot.com) as one. The Public Suffix List knows these cases.
"""
import ipaddress

from publicsuffixlist import PublicSuffixList

_psl = PublicSuffixList()


def base_domain(host):
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return ""
    try:
        ipaddress.ip_address(host.strip("[]"))
        return host                     # an IP address is its own "domain"
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    return _psl.privatesuffix(host) or host
