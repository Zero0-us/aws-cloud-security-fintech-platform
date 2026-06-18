def post_fork(server, worker):
    from gunicorn.http.wsgi import Response
    _orig = Response.default_headers

    def _patched(self):
        return [h for h in _orig(self) if not h.lower().startswith('server:')]

    Response.default_headers = _patched
