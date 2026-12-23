"""Optional official-source discovery using a configured Brave Search API key."""
from __future__ import annotations
import os
from urllib.parse import urlsplit
import httpx


class SearchProvider:
    """Search results identify candidates; retrieval and identity validation remain mandatory."""
    def search(self, university, domain, program, topic):
        raise NotImplementedError


class BraveSearchProvider(SearchProvider):
    def __init__(self, key):
        self.key = key

    def search(self, university, domain, program, topic):
        response = httpx.get('https://api.search.brave.com/res/v1/web/search',
                             params={'q':f'site:{domain} "{program}" {university} {topic}','count':5},
                             headers={'X-Subscription-Token':self.key,'Accept':'application/json'},timeout=10)
        response.raise_for_status()
        return [item['url'] for item in response.json().get('web',{}).get('results',[])
                if item.get('url') and ((urlsplit(item['url']).hostname or '') == domain or
                    (urlsplit(item['url']).hostname or '').endswith('.'+domain))]


def configured_search():
    key = os.getenv('BRAVE_SEARCH_API_KEY')
    return BraveSearchProvider(key) if key else None
