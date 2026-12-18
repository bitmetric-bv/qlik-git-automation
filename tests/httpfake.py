"""Gedeelde testhulp: vervangt requests.request en legt URL, methode, headers en payload vast."""

import json


class Resp:
    def __init__(self, status, data=None, method="GET", url="", text=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else json.dumps(data)
        self.request = type("Req", (), {"method": method, "url": url})()

    def json(self):
        return self._data


class Http:
    """Antwoorden per (methode, url-eindigt-op); een lijst wordt in volgorde gebruikt, het laatste antwoord herhaalt."""

    def __init__(self):
        self.calls, self.routes = [], []

    def on(self, method, suffix, status=200, data=None, text=None):
        self.routes.append([method, suffix, [Resp(status, data, method, suffix, text)]])
        return self

    def then(self, status, data=None, text=None):
        self.routes[-1][2].append(Resp(status, data, self.routes[-1][0], self.routes[-1][1], text))
        return self

    def __call__(self, method, url, headers=None, timeout=None, params=None, json=None, **kw):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "params": params, "json": json})
        for m, suffix, queue in self.routes:
            if m == method and url.endswith(suffix):
                resp = queue.pop(0) if len(queue) > 1 else queue[0]
                resp.request = type("Req", (), {"method": method, "url": url})()
                return resp
        raise AssertionError(f"onverwachte aanroep: {method} {url}")

    def sent(self, method, suffix):
        return [c for c in self.calls if c["method"] == method and c["url"].endswith(suffix)]
