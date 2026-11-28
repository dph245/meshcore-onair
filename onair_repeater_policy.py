"""Administrative repeater rules layered over the existing read-side evidence."""
from bisect import bisect_left


def migrate(db):
    """Add the administrative store inside the archive migration transaction."""
    db.execute('''CREATE TABLE IF NOT EXISTS repeater_admin (
        public_key TEXT PRIMARY KEY CHECK(typeof(public_key)='text' AND length(public_key)=64
            AND instr(public_key,char(0))=0 AND public_key NOT GLOB '*[^0-9a-f]*'),
        ignored INTEGER NOT NULL DEFAULT 0 CHECK(ignored IN (0,1)),
        latitude REAL,
        longitude REAL,
        valid_from REAL,
        approximate INTEGER NOT NULL DEFAULT 0 CHECK(approximate IN (0,1)),
        note TEXT NOT NULL DEFAULT '' CHECK(typeof(note)='text' AND instr(note,char(0))=0),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(typeof(revision)='integer' AND revision>=1),
        CHECK((latitude IS NULL AND longitude IS NULL AND valid_from IS NULL AND approximate=0)
            OR (latitude IS NOT NULL AND longitude IS NOT NULL
                AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
                AND (latitude<>0 OR longitude<>0)
                AND (valid_from IS NULL OR valid_from BETWEEN 0 AND 253402300799)))
    ) WITHOUT ROWID''')
    db.execute('PRAGMA user_version=19')


class RepeaterPolicy:
    """A snapshot of public read rules from the caller's SQLite transaction."""

    def __init__(self, db):
        rows = db.execute('''SELECT public_key,ignored,latitude,longitude,valid_from,approximate
            FROM repeater_admin WHERE ignored=1 OR latitude IS NOT NULL''')
        self._ignored = set()
        self._overrides = {}
        for key, ignored, latitude, longitude, valid_from, approximate in rows:
            if ignored:
                self._ignored.add(key)
            if latitude is not None:
                self._overrides[key] = (latitude, longitude, valid_from, bool(approximate))
        self._ignored_keys = sorted(self._ignored)

    def is_ignored(self, public_key):
        return public_key.lower() in self._ignored

    def has_ignored_prefix(self, token):
        """Identify sensitive unresolved tokens without changing identity resolution."""
        token = token.lower()
        if not token:
            return False
        index = bisect_left(self._ignored_keys, token)
        return index < len(self._ignored_keys) and self._ignored_keys[index].startswith(token)

    def position_at(self, public_key, stamp, fallback):
        """Resolve an identified repeater at an OnAir event time; defer evidence lookup."""
        key = public_key.lower()
        if key in self._ignored:
            return None, 'ignored'
        if stamp is not None and key in self._overrides:
            latitude, longitude, valid_from, approximate = self._overrides[key]
            if valid_from is None or stamp >= valid_from:
                return dict(latitude=latitude, longitude=longitude, approximate=approximate,
                            source='admin_override'), None
        return fallback()
