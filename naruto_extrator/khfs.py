"""Decodifica AssetBundles modificados da Tencent (UnityKHFS / UnityKHNFS / UnityKH1FS)
e os converte para UnityFS padrao (que o UnityPy entende).

Somente o indice (blocksInfo) e embaralhado; os blocos de dados sao LZ4 normais.
Algoritmo baseado na descricao do projeto AssetStudioMobile (KhBundleDecoder)."""
import struct
import lz4.block

KEY_A = b"X@85Pq!6v$lCt7UYsihH3!cPb1P71bo4lX59FXqY!VO$YiYsu!Keu3aVZwi5on5l"
KEY_B = b"hAi5luE8FlyblDdCTQC9uxnj3rkNwd1swrKI7Mx1aDFEe2B5h#3X&s54%GuSeHf@"
MAGICS = {b"UnityKH1FS": 2, b"UnityKHNFS": 1, b"UnityKHFS": 0}


def kh_version(data: bytes):
    for m, v in MAGICS.items():
        if data.startswith(m + b"\0"):
            return m, v
    return None, None


def _xor(buf: bytearray, key: bytes):
    k = len(key)
    full = (key * (len(buf) // k + 1))[: len(buf)]
    x = int.from_bytes(buf, "big") ^ int.from_bytes(full, "big")
    buf[:] = x.to_bytes(len(buf), "big")


def _rotr(buf: bytearray, start: int, end: int, r: int):
    """Rotaciona buf[start:end] 'r' posicoes para a direita."""
    seg = buf[start:end]
    n = len(seg)
    if n < 2:
        return
    r %= n
    if r:
        buf[start:end] = seg[-r:] + seg[:-r]


def decrypt_blocks_info(enc: bytes, version: int) -> bytes:
    b = bytearray(enc)
    n = len(b)
    nkey = struct.pack(">Q", n)
    if version == 0:
        _xor(b, KEY_A)
    elif version == 1:
        _xor(b, KEY_B)
        _xor(b, nkey)
    else:
        r = n % 7
        s = (r + 7) % n
        _rotr(b, 0, n, s)
        _xor(b, KEY_B if (n % 3 == 0 or n % 5 == 0 or r == 0) else KEY_A)
        _xor(b, nkey)
        if s > 1:
            step = (r + 1) % s
            for pos in range(0, n, s):
                _rotr(b, pos, min(pos + s, n), step)
            _rotr(b, 0, n, step)
    return bytes(b)


def to_unityfs(data: bytes) -> bytes:
    """Recebe um bundle KH e devolve bytes de um UnityFS padrao. Se ja for padrao, devolve igual."""
    magic, v = kh_version(data)
    if magic is None:
        return data
    L = len(magic)
    clen, plen, flags = struct.unpack(">III", data[L + 31:L + 43])
    start = L + 43 + (12 if v == 0 else 11)
    info = decrypt_blocks_info(data[start:start + clen], v)
    comp = flags & 0x3F
    if comp in (2, 3):
        info = lz4.block.decompress(info, uncompressed_size=plen)
    elif comp != 0:
        raise ValueError(f"compressao do indice desconhecida: {comp}")
    ds = start + clen
    if flags & 0x200:
        ds = (ds + 15) // 16 * 16
    body = data[ds:]
    head = b"UnityFS\0" + struct.pack(">I", 6) + b"5.x.x\0" + b"5.x.x\0"
    tail = struct.pack(">III", len(info), len(info), 0x40)  # 0x40 = blocos+diretorio juntos
    total = len(head) + 8 + len(tail) + len(info) + len(body)
    return head + struct.pack(">Q", total) + tail + info + body


def _cstr(d, o):
    e = d.index(b"\0", o)
    return d[o:e].decode("utf-8", "replace"), e + 1


def nomes_internos(data: bytes):
    """Nomes dos arquivos internos do bundle (ex.: 'CAB-<hash>', 'CAB-<hash>.resS').
    So le o cabecalho e o indice: basta passar o comeco do arquivo (tamanho_cabecalho())."""
    magic, v = kh_version(data)
    if magic is not None:
        L = len(magic)
        clen, plen, flags = struct.unpack(">III", data[L + 31:L + 43])
        start = L + 43 + (12 if v == 0 else 11)
        info = decrypt_blocks_info(data[start:start + clen], v)
    elif data.startswith(b"UnityFS\0"):
        o = 8
        ver, = struct.unpack(">I", data[o:o + 4])
        _, o = _cstr(data, o + 4)
        _, o = _cstr(data, o)
        o += 8
        clen, plen, flags = struct.unpack(">III", data[o:o + 12])
        o += 12
        if ver >= 7:
            o = (o + 15) // 16 * 16
        if flags & 0x80:
            raise ValueError("indice no fim do arquivo")
        info = data[o:o + clen]
    else:
        raise ValueError("nao e AssetBundle")
    comp = flags & 0x3F
    if comp in (2, 3):
        info = lz4.block.decompress(info, uncompressed_size=plen)
    elif comp != 0:
        raise ValueError(f"compressao do indice desconhecida: {comp}")
    o = 16
    nb, = struct.unpack(">i", info[o:o + 4])
    o += 4 + nb * 10
    nn, = struct.unpack(">i", info[o:o + 4])
    o += 4
    nomes = []
    for _ in range(nn):
        o += 20
        n, o = _cstr(info, o)
        nomes.append(n)
    return nomes


def tamanho_cabecalho(data: bytes) -> int:
    """Quantos bytes do comeco do arquivo bastam para nomes_internos()."""
    magic, v = kh_version(data)
    if magic is not None:
        L = len(magic)
        clen = struct.unpack(">I", data[L + 31:L + 35])[0]
        return L + 43 + (12 if v == 0 else 11) + clen
    return 4096
