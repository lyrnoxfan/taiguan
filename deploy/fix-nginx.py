#!/usr/bin/env python3
"""Fix the /taiguan/ws/ nginx location on ali-gz.

The first patch attempt used an unquoted heredoc, so the remote shell ate
$http_upgrade / $host and left `proxy_set_header Upgrade ;` (nginx -t fails).
This script restores each file from its .pre-taiguan backup (or strips the
broken block) and inserts a correct location block. Idempotent.
"""
import sys

LOC = """    location /taiguan/ws/ {
        proxy_pass http://127.0.0.1:8765;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }
"""

PATHS = [
    "/etc/nginx/sites-enabled/fanzha80",
    "/etc/nginx/sites-enabled/fanzha80.bak-202611072002",
]

for path in PATHS:
    try:
        s = open(path).read()
    except FileNotFoundError:
        print("skip missing", path)
        continue
    if "/taiguan/ws/" in s and "$http_upgrade" in s:
        print("already correct:", path)
        continue
    # Restore original from backup made before the first patch attempt.
    try:
        s = open(path + ".pre-taiguan").read()
        print("restored from backup:", path)
    except FileNotFoundError:
        # No backup: strip the broken location block.
        import re
        s2 = re.sub(r"    location /taiguan/ws/ \{.*?\n    \}\n", "", s,
                    count=1, flags=re.S)
        assert s2 != s, path
        s = s2
        print("stripped broken block:", path)
    assert "/taiguan/ws/" not in s, path
    s2 = s.replace("    location / {", LOC + "    location / {", 1)
    assert s2 != s, path
    open(path, "w").write(s2)
    print("patched:", path)
print("done")
