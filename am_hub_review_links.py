"""Email projection of already-shared links; never resolve URLs or read draft/assets."""
import re
from urllib.parse import urlsplit, unquote, parse_qsl
from am_hub_editorial import valid_url


def shared_links(doc):
    result=[];seen=set()
    for resource in doc.get('shared_resources', []):
        if not isinstance(resource, dict) or resource.get('client_visible') is not True:
            continue
        try:
            url=valid_url(resource.get('url', ''))
            if not url:continue  # private attachment, never publish an asset identifier
            parsed=urlsplit(url)
            path=unquote(parsed.path).casefold()
            if re.search(r'(^|/)(edit|editor|admin|manage)(/|$)',path):continue
            query=parse_qsl(parsed.query,keep_blank_values=True)
            if any(k.casefold() in {'token','access_token','key','api_key','signature','sig','redirect','redirect_uri','url','edit','editor'}
                   or k.casefold() in {'mode','action','permission','access'} and v.casefold() not in {'view','read','readonly'}
                   for k,v in query):continue
            if parsed.fragment:continue
            view_only=False
            if parsed.hostname in {'canva.com','www.canva.com'}:
                # Canva shared view route; never rewrite an edit URL into a view URL.
                if not re.fullmatch(r'/design/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)?/view/?',parsed.path):continue
                view_only=True
            if url in seen:continue
            seen.add(url)
            result.append(dict(label=str(resource.get('label') or 'Enlace compartido')[:120],url=url,view_only=view_only))
        except (TypeError,ValueError,AttributeError):
            continue
    return result
