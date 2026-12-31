"""Compile the shared header check, and check the actual pkg-config requests."""
from pathlib import Path
import re
import subprocess
import os
import json

root = Path(__file__).resolve().parents[3]
text = (root/'configure.ac').read_text()
header = '#include <openssl/opensslv.h>'
guard, = re.findall(r'#include <openssl/opensslv.h>\n\s*#if OPENSSL_VERSION_NUMBER < 0x30500000L\n\s*#error OpenSSL 3.5 or later required for ML-DSA-44\n\s*#endif', text)
# The actual include flags must be in scope for both configure routes.
flags = 'CXXFLAGS="${CXXFLAGS} ${CRYPTO_CFLAGS} ${SSL_CFLAGS}"'
if not text.index(flags) < text.index(guard) < text.index('AC_CHECK_DECLS([EVP_MD_CTX_new]'):
    raise ValueError('header check outside the shared OpenSSL check')
requirements = []
for name in ('SSL', 'CRYPTO'):
    req, = re.findall(r'PKG_CHECK_MODULES\(\['+name+r'\], \[(lib\w+ >= 3\.5\.0)\]\)', text)
    subprocess.run(['pkg-config', '--exists', req], check=True)
    requirements.append(req)

attempts = {}
for label, override in (('installed', ''), ('3.4.0-marker', '0x30400000L'),
                         ('3.5.0-marker', '0x30500000L')):
    source = guard if not override else guard.replace(header,
        header+'\n#undef OPENSSL_VERSION_NUMBER\n#define OPENSSL_VERSION_NUMBER '+override)
    result = subprocess.run(['c++', '-I'+str(Path(os.environ['XCHAIN_DEPS'])/'include'),
                             '-x', 'c++', '-fsyntax-only', '-'], input=source+'\n',
                            text=True, capture_output=True)
    ok = not result.returncode
    if ok == (label == '3.4.0-marker') or (not ok and 'OpenSSL 3.5 or later' not in result.stderr):
        raise ValueError('unexpected header result: '+label)
    attempts[label] = ok
print(json.dumps(dict(case='configure-criteria', common_header=True, pkg_config=requirements, header=attempts,
                      libcrypto=subprocess.check_output(['pkg-config', '--modversion', 'libcrypto'],
                                                         text=True).strip(), passed=True)))
