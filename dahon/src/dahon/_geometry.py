"""Point, Rect, Quad and Matrix: PyMuPDF's geometry."""
from __future__ import annotations


# ------------------------------------------------------------------ geometry
class Point:
    __slots__ = ("x", "y")

    def __init__(self, x=0.0, y=0.0):
        if not isinstance(x, (int, float)):          # Point((x, y)) or Point(other_point)
            x, y = (x.x, x.y) if hasattr(x, "x") else (x[0], x[1])
        self.x, self.y = float(x), float(y)

    def __iter__(self):
        return iter((self.x, self.y))

    def __getitem__(self, i):
        return (self.x, self.y)[i]

    def __len__(self):
        return 2

    def __eq__(self, o):
        return tuple(self) == tuple(o)

    def __mul__(self, m):
        """The point moved by a Matrix (PyMuPDF: point * matrix)."""
        m = Matrix(m)
        return Point(self.x * m.a + self.y * m.c + m.e, self.x * m.b + self.y * m.d + m.f)

    def __add__(self, o):
        return Point(self.x + o[0], self.y + o[1])

    def __sub__(self, o):
        return Point(self.x - o[0], self.y - o[1])

    def __repr__(self):
        return f"Point({self.x:g}, {self.y:g})"

class Rect:
    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, *a):
        if len(a) == 1:
            a = tuple(a[0])
        if len(a) == 2:                               # Rect(top_left, bottom_right)
            a = (a[0][0], a[0][1], a[1][0], a[1][1])
        if len(a) not in (0, 4):
            raise ValueError("Rect needs 4 numbers")
        self.x0, self.y0, self.x1, self.y1 = (float(v) for v in (a or (0, 0, 0, 0)))

    width = property(lambda s: max(0.0, s.x1 - s.x0))
    height = property(lambda s: max(0.0, s.y1 - s.y0))
    tl = top_left = property(lambda s: Point(s.x0, s.y0))
    br = bottom_right = property(lambda s: Point(s.x1, s.y1))
    is_empty = property(lambda s: s.x0 >= s.x1 or s.y0 >= s.y1)

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    def __getitem__(self, i):
        return tuple(self)[i]

    def __len__(self):
        return 4

    def __eq__(self, o):
        try:
            return tuple(self) == tuple(o)
        except TypeError:
            return False

    def __add__(self, o):
        """Rect + (dx0, dy0, dx1, dy1) moves each edge; Rect + number moves all four (PyMuPDF semantics)."""
        o = (o,) * 4 if isinstance(o, (int, float)) else tuple(o)
        return Rect(*(a + b for a, b in zip(self, o)))

    def __or__(self, o):                              # union
        if self.is_empty:
            return Rect(o)
        o = Rect(o)
        if o.is_empty:
            return Rect(self)
        return Rect(min(self.x0, o.x0), min(self.y0, o.y0), max(self.x1, o.x1), max(self.y1, o.y1))

    def __and__(self, o):                             # intersection
        o = Rect(o)
        r = Rect(max(self.x0, o.x0), max(self.y0, o.y0), min(self.x1, o.x1), min(self.y1, o.y1))
        return r if not r.is_empty else Rect()

    def __mul__(self, m):
        """The smallest rect around this one moved by a Matrix (PyMuPDF: rect * matrix)."""
        if isinstance(m, (int, float)):
            return Rect(self.x0 * m, self.y0 * m, self.x1 * m, self.y1 * m)
        pts = [Point(x, y) * m for x in (self.x0, self.x1) for y in (self.y0, self.y1)]
        return Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))

    def normalize(self) -> "Rect":
        self.x0, self.x1 = min(self.x0, self.x1), max(self.x0, self.x1)
        self.y0, self.y1 = min(self.y0, self.y1), max(self.y0, self.y1)
        return self

    def intersects(self, o) -> bool:
        return not (self & o).is_empty

    def contains(self, o) -> bool:
        if len(o) == 2:
            return self.x0 <= o[0] <= self.x1 and self.y0 <= o[1] <= self.y1
        o = Rect(o)
        return self.x0 <= o.x0 and self.y0 <= o.y0 and o.x1 <= self.x1 and o.y1 <= self.y1

    __contains__ = contains

    def __repr__(self):
        return "Rect(%g, %g, %g, %g)" % tuple(self)


class Quad:
    """Four points (upper left, upper right, lower left, lower right), as in a highlight's QuadPoints."""

    def __init__(self, *pts):
        if len(pts) == 1:
            pts = tuple(pts[0])
        if len(pts) == 4 and all(isinstance(v, (int, float)) for v in pts):   # Quad(rect-like numbers)
            r = Rect(*pts)
            pts = (r.tl, (r.x1, r.y0), (r.x0, r.y1), r.br)
        self.ul, self.ur, self.ll, self.lr = (Point(p) for p in pts)

    @property
    def rect(self) -> Rect:
        xs = [p.x for p in (self.ul, self.ur, self.ll, self.lr)]
        ys = [p.y for p in (self.ul, self.ur, self.ll, self.lr)]
        return Rect(min(xs), min(ys), max(xs), max(ys))

    def __iter__(self):
        return iter((self.ul, self.ur, self.ll, self.lr))

    def __repr__(self):
        return f"Quad({self.ul!r}, {self.ur!r}, {self.ll!r}, {self.lr!r})"


class Matrix:
    """PyMuPDF's Matrix, for what Dahon draws: Matrix(s, s) (a scale) or Matrix(a, b, c, d, e, f)."""
    __slots__ = ("a", "b", "c", "d", "e", "f")

    def __init__(self, *v):
        if len(v) == 1:
            v = tuple(v[0])
        if len(v) == 2:
            v = (v[0], 0.0, 0.0, v[1], 0.0, 0.0)
        if len(v) != 6:
            raise ValueError("Matrix needs 2 or 6 numbers")
        self.a, self.b, self.c, self.d, self.e, self.f = (float(x) for x in v)

    def __iter__(self):
        return iter((self.a, self.b, self.c, self.d, self.e, self.f))

    def __getitem__(self, i):
        return tuple(self)[i]

    def __mul__(self, m):
        """self, then m (PyMuPDF's order)."""
        m = Matrix(m)
        return Matrix(self.a * m.a + self.b * m.c, self.a * m.b + self.b * m.d,
                      self.c * m.a + self.d * m.c, self.c * m.b + self.d * m.d,
                      self.e * m.a + self.f * m.c + m.e, self.e * m.b + self.f * m.d + m.f)

    def __invert__(self):
        det = self.a * self.d - self.b * self.c
        if not det:
            return Matrix(0, 0, 0, 0, 0, 0)
        a, b, c, d = self.d / det, -self.b / det, -self.c / det, self.a / det
        return Matrix(a, b, c, d, -(self.e * a + self.f * c), -(self.e * b + self.f * d))

    def __eq__(self, o):
        try:
            return all(abs(x - y) < 1e-9 for x, y in zip(self, Matrix(o)))
        except (TypeError, ValueError):
            return False

    def __repr__(self):
        return "Matrix(%g, %g, %g, %g, %g, %g)" % tuple(self)
