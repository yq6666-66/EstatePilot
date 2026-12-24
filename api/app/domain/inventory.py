"""Reproducible synthetic property snapshot. All routes refer to one fictional office."""

from random import Random

INVENTORY_VERSION = "inventory-20261223-1"
COMMUTE_VERSION = "routes-20261223-1"
OFFICE = "云港中心"

# id, community, district, rent, rooms, size, allows cats, metro m, transit min, walk min, listed
_FIXTURES = (
    ("A-032", "栖桐苑", "松石区", 3000, 2, 68, True, 500, 35, 30, True),
    ("B-107", "澜庭里", "云港区", 3150, 2, 72, True, 250, 28, 26, True),
    ("C-156", "松石公寓", "松石区", 3400, 2, 76, True, 180, 32, None, True),
    ("D-084", "云杉里", "北岸区", 2950, 2, 66, False, 350, 30, 27, True),
)
_FIELDS = ("id", "name", "area", "rent", "rooms", "size", "cat", "metro_m", "commute", "walk", "available")
_DISTRICTS = (
    ("松石区", ("柳汀", "和风", "春岚", "青砚")),
    ("云港区", ("云川", "岚桥", "滨河", "映江")),
    ("北岸区", ("梧桐", "栖霞", "桥北", "碧水")),
    ("东林区", ("桂溪", "东屿", "南池", "银杏")),
    ("西浦区", ("北辰", "听风", "朝晖", "梨香")),
)


def listings() -> list[dict]:
    """One synthetic unit per ID. Returning fresh records keeps trials isolated."""
    result = [dict(zip(_FIELDS, row, strict=True)) for row in _FIXTURES]
    rng = Random(20261223)
    for i in range(296):
        district, communities = _DISTRICTS[i % len(_DISTRICTS)]
        name = rng.choice(communities) + rng.choice(("府", "花园", "里", "新苑", "公寓"))
        rooms = rng.choice((1, 1, 2, 2, 3, 3, 4))
        size = 21 * rooms + rng.randint(9, 31)
        # Additional two-bedroom stock is in a higher price band. The four
        # reference homes exercise the lower-band decision boundaries.
        rent = {1: 1600, 2: 3550, 3: 3400, 4: 4700}[rooms] + rng.randrange(0, 29) * 50
        result.append(
            {
                "id": f"R-{i + 1:03d}",
                "name": name,
                "area": district,
                "rent": rent,
                "rooms": rooms,
                "size": size,
                "cat": rng.choice((True, True, False, None)),
                "metro_m": None if i % 29 == 0 else rng.randint(2, 33) * 50,
                "commute": None if i % 23 == 0 else rng.randint(17, 75),
                "walk": None if i % 19 == 0 else rng.randint(8, 60),
                "available": i % 17 != 0,
            }
        )
    return result


def route(home: dict, destination: str, transport: str) -> int | None:
    # A transit estimate is never a substitute for a missing walk time.
    if destination != OFFICE:
        return None
    return {"步行": home.get("walk"), "地铁": home.get("commute")}.get(transport)
