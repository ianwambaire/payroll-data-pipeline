"""Mock tax-authority submission gateway for the Etaxfiler technical assessment (Track B).

Run:   python mock_gateway.py            (listens on http://127.0.0.1:8099)
Needs: Python 3.9+, standard library only.

POST /v1/returns/batch
  Headers: Content-Type: application/json, Idempotency-Key: <string>   (required)
  Body:    {"records": [{"kra_pin": "A123456789B", "period": "2026-10", "paye": "15503.60"}, ...]}

Behaviour you must handle:
  * Missing Idempotency-Key           -> 400
  * Same key sent again               -> same stored response, header X-Idempotent-Replay: true (no double processing)
  * Every 3rd NEW key                 -> 503 on first attempt (nothing stored; a retry with the same key succeeds)
  * Every 5th NEW key                 -> 429 with Retry-After: 1 on first attempt (same rule)
  * Bad records (invalid PIN, bad period, negative/non-numeric paye) are rejected per record, not per batch:
    200 {"accepted": n, "rejected": [{"index": i, "reason": "..."}], "receipt": "RCPT-..."}
GET /v1/receipts/<receipt>              -> 200 with the stored batch result, or 404
"""
import json,re,threading
from http.server import BaseHTTPRequestHandler,HTTPServer
PIN=re.compile(r'^[AP]\d{9}[A-Z]$'); PERIOD=re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')
STORE,RECEIPTS,SEEN_NEW={},{},[0]; LOCK=threading.Lock(); FAILED_ONCE=set()
class H(BaseHTTPRequestHandler):
    def _send(self,code,obj,extra=None):
        b=json.dumps(obj).encode(); self.send_response(code)
        self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(b)))
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        m=re.match(r'^/v1/receipts/(RCPT-\d+)$',self.path)
        if m and m.group(1) in RECEIPTS: return self._send(200,RECEIPTS[m.group(1)])
        self._send(404,{'error':'not found'})
    def do_POST(self):
        if self.path!='/v1/returns/batch': return self._send(404,{'error':'not found'})
        key=self.headers.get('Idempotency-Key')
        if not key: return self._send(400,{'error':'Idempotency-Key header required'})
        try: body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or b'{}')
        except Exception: return self._send(400,{'error':'invalid JSON'})
        recs=body.get('records')
        if not isinstance(recs,list) or not recs: return self._send(422,{'error':'records must be a non-empty list'})
        with LOCK:
            if key in STORE: return self._send(200,STORE[key],{'X-Idempotent-Replay':'true'})
            if key not in FAILED_ONCE:
                SEEN_NEW[0]+=1; n=SEEN_NEW[0]
                if n%3==0: FAILED_ONCE.add(key); return self._send(503,{'error':'temporarily unavailable'})
                if n%5==0: FAILED_ONCE.add(key); return self._send(429,{'error':'slow down'},{'Retry-After':'1'})
            rejected,ok=[],0
            for i,r in enumerate(recs):
                try:
                    if not PIN.match(str(r.get('kra_pin',''))): raise ValueError('invalid kra_pin')
                    if not PERIOD.match(str(r.get('period',''))): raise ValueError('invalid period')
                    if float(r.get('paye'))<0: raise ValueError('paye must be >= 0')
                    ok+=1
                except Exception as e: rejected.append({'index':i,'reason':str(e) if isinstance(e,ValueError) else 'invalid paye'})
            rc=f"RCPT-{len(RECEIPTS)+1:05d}"; res={'accepted':ok,'rejected':rejected,'receipt':rc}
            STORE[key]=res; RECEIPTS[rc]=res
        self._send(200,res)
    def log_message(self,*a): pass
if __name__=='__main__':
    print('Mock gateway on http://127.0.0.1:8099'); HTTPServer(('127.0.0.1',8099),H).serve_forever()
