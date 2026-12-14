"""Minimal reader for Ruby 1.8/1.9 Marshal dumps (as used by RPG Maker XP/VX/VX Ace data files)."""
import struct


class Sym(str):
    __slots__ = ()


class RObject:
    __slots__ = ("cls", "ivars")

    def __init__(self, cls, ivars=None):
        self.cls = cls
        self.ivars = ivars if ivars is not None else {}

    def __repr__(self):
        return f"<{self.cls} {list(self.ivars)[:6]}>"


class UDef:
    """_dump-style object (RGSS Table / Color / Tone, Bignum-free)."""
    __slots__ = ("cls", "data")

    def __init__(self, cls, data):
        self.cls = cls
        self.data = data

    def __repr__(self):
        return f"<{self.cls} userdef {len(self.data)}B>"

    def table(self):
        dim, xs, ys, zs, n = struct.unpack_from("<5I", self.data, 0)
        vals = struct.unpack_from(f"<{n}i", self.data, 20)
        return dim, xs, ys, zs, list(vals)


class RClass:
    __slots__ = ("path",)

    def __init__(self, path):
        self.path = path


class RUser:
    """old-style UserDef (U): class + wrapped value."""
    __slots__ = ("cls", "value")

    def __init__(self, cls, value):
        self.cls = cls
        self.value = value


class Reader:
    def __init__(self, data):
        if data[:2] not in (b"\x04\x08", b"\x04\x07"):
            raise ValueError("not a Marshal dump: " + data[:4].hex())
        self.d = data
        self.p = 2
        self.symbols = []
        self.objects = []

    def byte(self):
        b = self.d[self.p]
        self.p += 1
        return b

    def bytes(self, n):
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def long(self):
        c = self.byte()
        if c == 0:
            return 0
        if 1 <= c <= 4:
            return int.from_bytes(self.bytes(c), "little")
        if c >= 253:
            return int.from_bytes(self.bytes(256 - c), "little", signed=True)
        if c > 128:
            return c - 256 + 5
        return c - 5

    def context(self):
        s = max(0, self.p - 24)
        return f"@{self.p}: {self.d[s:self.p].hex(' ')} | {self.d[self.p:self.p + 16].hex(' ')}"

    def sym(self):
        raw = self.bytes(self.long())
        self.symbols.append(raw)
        return self.symname(raw)

    @staticmethod
    def symname(raw):
        # Ruby 1.9 stores "ET" + encoded index + name for non-binary symbols.
        if raw[:2] == b"ET":
            c = raw[2]
            if 1 <= c <= 4:
                return raw[3 + c:].decode("utf-8", "replace")
            if c >= 5:
                return raw[3:].decode("utf-8", "replace")
        return raw.decode("utf-8", "replace")

    def value(self):
        t = self.byte()
        ch = chr(t)
        if ch in "0TF":
            return {"0": None, "T": True, "F": False}[ch]
        if ch == "i":
            return self.long()
        if ch == "@":
            return self.objects[self.long()]
        if ch == ":":
            return Sym(self.sym())
        if ch == ";":
            return Sym(self.symname(self.symbols[self.long()]))
        if ch == '"':
            n = self.long()
            s = self.bytes(n)
            self.objects.append(s)
            return s
        if ch == "I":
            s = self.value()
            n = self.long()
            for _ in range(n):
                self.value()
                self.value()
            return s
        if ch == "[":
            n = self.long()
            arr = []
            self.objects.append(arr)
            for _ in range(n):
                arr.append(self.value())
            return arr
        if ch == "{":
            n = self.long()
            h = {}
            self.objects.append(h)
            for _ in range(n):
                k = self.value()
                v = self.value()
                h[k] = v
            return h
        if ch == "o":
            cls = str(self.value())
            obj = RObject(cls)
            self.objects.append(obj)
            n = self.long()
            for _ in range(n):
                k = self.value()
                obj.ivars[k] = self.value()
            return obj
        if ch == "u":
            cls = str(self.value())
            n = self.long()
            data = self.bytes(n)
            u = UDef(cls, data)
            self.objects.append(u)
            return u
        if ch == "U":
            cls = str(self.value())
            u = RUser(cls, None)
            self.objects.append(u)
            u.value = self.value()
            return u
        if ch == "l":
            sign = self.byte() == 43 and 1 or -1
            n = self.long()
            v = 0
            for i in range(n):
                v |= struct.unpack_from("<H", self.bytes(2))[0] << (16 * i)
            val = sign * v
            self.objects.append(val)
            return val
        if ch == "f":
            n = self.long()
            if n == 0:
                val = 0.0
            else:
                b = self.bytes(n).split(b"\0")[0].decode("ascii", "replace")
                if b in ("inf", "-inf", "nan"):
                    val = {"inf": float("inf"), "-inf": float("-inf"), "nan": float("nan")}[b]
                else:
                    val = float(b)
            self.objects.append(val)
            return val
        if ch in "cm":
            val = RClass(self.bytes(self.long()).decode("utf-8", "replace"))
            self.objects.append(val)
            return val
        if ch == "e" or ch == "C":
            self.value()  # extended module / class symbol
            return self.value()
        if ch == "d":
            cls = str(self.value())
            obj = RObject(cls)
            self.objects.append(obj)
            n = self.long()
            for _ in range(n):
                obj.ivars[str(self.value())] = self.value()
            return obj
        if ch == "/":
            s = self.bytes(self.long())
            self.objects.append(s)
            n = self.long()
            for _ in range(n):
                self.value()
                self.value()
            return s
        if ch == "S":
            cls = str(self.value())
            n = self.long()
            self.objects.append(None)
            members = [self.value() for _ in range(n)]
            obj = RObject(cls, dict(zip(members, [None] * n)))
            self.objects[-1] = obj
            for m in members:
                obj.ivars[m] = self.value()
            return obj
        raise ValueError(f"unsupported marshal type {ch!r} (0x{t:02x}) at {self.p - 1} {self.context()}")

    def load(self):
        v = self.value()
        return v


def loads(data):
    return Reader(data).load()


def load_file(path):
    with open(path, "rb") as f:
        return loads(f.read())
