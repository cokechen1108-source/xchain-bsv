"""Link temporary, counting-only probes from matching prebuilt Ninja trees."""
from hashlib import sha256
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BEFORE = 'b7127c0c26a95a27e66507fe192cf816dad37983'

# Inject only in a temporary translation unit. No parameter, switch or logging
# code is compiled into the shipping binaries. No cryptographic data is logged.
TRACE = r'''
#include <cstdio>
#include <functional>
#include <thread>

namespace {
thread_local uint32_t currentFlags = 0;
void tally(const char* label) {
    const auto thread = std::hash<std::thread::id>{}(std::this_thread::get_id());
    std::fprintf(stderr, "PQ_EVT %s %zu %u\n", label, thread, currentFlags);
}
[[maybe_unused]] bool tallyLookup(bool hit) {
    tally(hit ? "hit" : "miss");
    return hit;
}
}
#define EVP_DigestVerify(...) (tally("verify"), (EVP_DigestVerify)(__VA_ARGS__))
#define IsKeyInScriptCache(...) tallyLookup((IsKeyInScriptCache)(__VA_ARGS__))
'''


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def source(name, old):
    if old:
        return subprocess.check_output(['git', 'show', BEFORE+':'+name], cwd=ROOT)
    return (ROOT/name).read_bytes()


def prepare(build, tmp, old):
    """Replace only the object under observation; keep the original link inputs."""
    tmp.mkdir(mode=0o700)
    (tmp/'script').mkdir()
    for ext in ('h', 'cpp'):
        suffix = 'script/pq_signature.'+ext
        raw = source('src/'+suffix,old)
        if ext=='cpp':
            marker = b'namespace pq {'
            if raw.count(marker)!=1 or raw.count(b'EVP_DigestVerify(')!=1:
                raise ValueError('inspect changed ML-DSA implementation')
            raw = raw.replace(marker,TRACE.encode()+marker)
            pos = raw.index(b'\n{\n',raw.index(b'std::optional<const char*> VerifyInput('))+3
            raw = raw[:pos]+b'    currentFlags = flags;\n'+raw[pos:]
        (tmp/suffix).write_bytes(raw)
    cmds = subprocess.check_output(['ninja','-t','commands','bitcoind'],text=True,
                                   cwd=build).splitlines()
    flags, = [shlex.split(c) for c in cmds if ' -c ' in c and '/src/script/pq_signature.cpp' in c]
    link = shlex.split(cmds[-1])
    if link[:2]!=[':','&&'] or link[-2:]!=['&&',':'] or flags[-2]!='-c':
        raise ValueError('unexpected Ninja format')
    link = link[2:-2]
    if link[link.index('-o')+1]!='src/bitcoind':
        raise ValueError('unexpected daemon link output')
    entry, = [word for word in link if word.endswith('/bitcoind.cpp.o')]

    def compile_one(src,dest):
        subprocess.run([flags[0],'-I',tmp,*flags[1:flags.index('-MD')],'-c',src,'-o',dest],
                       check=True,cwd=build)

    obj = tmp/'counter.o'
    compile_one(tmp/'script/pq_signature.cpp',obj)
    link[link.index('-o')+1] = tmp/'counted'
    # Object ahead of static archives prevents the normal copy being linked.
    subprocess.run([link[0],obj,*link[1:]],check=True,cwd=build)
    if not old:
        compile_one(Path(__file__).with_name('verify_cache.cpp').resolve(),tmp/'cache.o')
        link[link.index(entry)] = tmp/'cache.o'
        link[link.index('-o')+1] = tmp/'cache'
        subprocess.run([link[0],obj,*link[1:]],check=True,cwd=build)
    return tmp/'counted'
