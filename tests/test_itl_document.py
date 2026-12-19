"""ItlDocument (edit mode): untouched bytes stay identical, edits touch only their playlists."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from pytuneslib import ItlDocument
from pytuneslib.itl import chunks as C
from pytuneslib.itl.crypto import decrypt_file
from pytuneslib.itl.reader import parse_itl, read_itl
from pytuneslib.itl.writer import _POOLS, itl_bytes
from pytuneslib.model import Library, Playlist, Track

SAMPLE_ITL = Path(__file__).resolve().parent.parent / "samples" / "iTunes Library.itl"
D0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def _raw() -> bytes:
    tracks = [Track(track_id=1000 + 2 * i, location=rf"C:\M\{i}.mp3", name=f"T{i}", size=1,
                    total_time=1, date_modified=D0, date_added=D0) for i in range(4)]
    pls = [Playlist(5000, "Library", [t.track_id for t in tracks], master=True, visible=False),
           Playlist(5001, "Folder", [1000, 1002], folder=True, persistent_id="00000000000000F0"),
           Playlist(5002, "Child", [1000, 1002], parent_persistent_id="00000000000000F0",
                    persistent_id="00000000000000C1"),
           Playlist(5003, "Other", [1004], persistent_id="00000000000000C2")]
    return itl_bytes(Library(tracks=tracks, playlists=pls, date=D0, persistent_id="0123456789ABCDEF"))


def _sections(raw: bytes) -> dict[int, bytes]:
    itl = parse_itl(raw)
    return {s.type: C.serialize_payload([s], 0x90) for s in itl.sections if s.type != C.SEC_HDFM}


def _hpims(raw: bytes) -> dict[str, bytes]:
    from pytuneslib.itl.document import ItlDocument as D

    itl = parse_itl(raw)
    return {D._pid(c): C.serialize_payload([_one(c)], 0x90) for c in itl.section(C.SEC_PLAYLISTS).items("hpim")}


def _one(c: C.Chunk) -> C.Section:
    s = C.new_section(C.SEC_PLAYLISTS)
    s.chunks.append(c)
    return s


def test_open_save_without_edits_is_identical(tmp_path):
    raw = _raw()
    doc = ItlDocument(raw)
    assert not doc.edited and doc.to_bytes() == raw
    assert doc.save(tmp_path / "x.itl").read_bytes() == raw
    assert parse_itl(raw).to_bytes() == raw  # re-serialising the tree is lossless too


def test_add_playlist_touches_only_playlist_section_and_counts(tmp_path):
    raw = _raw()
    doc = ItlDocument(raw)
    p = doc.add_playlist("New", [1006, 1000], parent="00000000000000F0")
    out = doc.save(tmp_path / "x.itl").read_bytes()
    before, after = _sections(raw), _sections(out)
    assert [t for t in before if before[t] != after[t]] == [C.SEC_PLAYLISTS]
    old, new = _hpims(raw), _hpims(out)
    # existing playlists byte-identical, except the parent folder whose child rules gained one entry
    assert [k for k, v in old.items() if new[k] != v] == ["00000000000000F0"]
    from pytuneslib.itl.folders import criteria_children
    folder = next(x for x in read_itl_bytes(out).playlists if x.persistent_id == "00000000000000F0")
    assert criteria_children(folder.smart_criteria) == ["00000000000000C1", p.persistent_id]
    assert set(new) - set(old) == {p.persistent_id}
    back = read_itl_bytes(out)
    q = next(x for x in back.playlists if x.persistent_id == p.persistent_id)
    assert (q.name, q.track_ids, q.parent_persistent_id) == ("New", [1006, 1000], "00000000000000F0")
    assert int.from_bytes(decrypt_file(out)[0][0x48:0x4C], "big") == 5
    ids = [t.track_id for t in back.tracks] + [x.playlist_id for x in back.playlists]
    assert len(ids) == len(set(ids)) and q.playlist_id > 5003


def test_update_rename_tracks_and_move(tmp_path):
    doc = ItlDocument(_raw())
    item_before = next(k for k in doc._chunk("00000000000000C1").kids("hptm") if k.u32(0x18) == 1002)
    doc.update_playlist("00000000000000C1", name="Renamed", track_ids=[1002, 1004], parent=None)
    item_after = next(k for k in doc._chunk("00000000000000C1").kids("hptm") if k.u32(0x18) == 1002)
    assert bytes(item_after.head) == bytes(item_before.head)  # kept item keeps its id/pid
    back = read_itl(doc.save(tmp_path / "x.itl"))
    c = next(p for p in back.playlists if p.persistent_id == "00000000000000C1")
    assert (c.name, c.track_ids, c.parent_persistent_id) == ("Renamed", [1002, 1004], None)
    other = next(p for p in back.playlists if p.persistent_id == "00000000000000C2")
    assert other.track_ids == [1004] and other.name == "Other"


def test_remove_and_validation():
    doc = ItlDocument(_raw())
    with pytest.raises(ValueError):
        doc.remove_playlist("00000000000000F0")  # non-empty folder
    with pytest.raises(ValueError):
        doc.add_playlist("x", [999])  # unknown track
    with pytest.raises(ValueError):
        doc.add_playlist("x", parent="00000000000000C2")  # parent is not a folder
    with pytest.raises(ValueError):
        doc.update_playlist("00000000000000F0", parent="00000000000000F0")
    with pytest.raises(KeyError):
        doc.update_playlist("FFFFFFFFFFFFFFFF", name="x")
    master = next(p for p in doc.library.playlists if p.master)
    with pytest.raises(ValueError):
        doc.remove_playlist(master.persistent_id)
    assert doc.remove_playlist("00000000000000F0", recursive=True) == ["00000000000000C1", "00000000000000F0"]
    assert [p.name for p in doc.library.playlists] == ["Library", "Other"]


def test_refuses_live_dir(fake_home):
    with pytest.raises(PermissionError):
        ItlDocument(_raw()).save(fake_home / "Music" / "iTunes" / "iTunes Library.itl")


# --- on the real sample (skipped without samples/) ------------------------------------------

@pytest.fixture(scope="module")
def sample_raw():
    if not SAMPLE_ITL.exists():
        pytest.skip("sample itl missing")
    return SAMPLE_ITL.read_bytes()


def test_sample_noop_save_identical(sample_raw):
    assert ItlDocument(sample_raw).to_bytes() == sample_raw
    assert parse_itl(sample_raw).to_bytes() == sample_raw


def test_sample_edit_keeps_everything_else(sample_raw):
    doc = ItlDocument(sample_raw)
    lib = doc.library
    folder = next(p for p in lib.playlists if p.folder)
    target = next(p for p in lib.playlists if not p.master and not p.folder and not p.smart
                  and not p.distinguished_kind and len(p.track_ids) > 1)
    new = doc.add_playlist("pytuneslib test", [t.track_id for t in lib.tracks[:5]], parent=folder.persistent_id)
    doc.update_playlist(target.persistent_id, track_ids=target.track_ids[:1])
    out = doc.to_bytes()
    before, after = _sections(sample_raw), _sections(out)
    assert [t for t in before if before[t] != after[t]] == [C.SEC_PLAYLISTS]
    old, cur = _hpims(sample_raw), _hpims(out)
    changed = {k for k in old if old[k] != cur[k]}
    assert changed == {target.persistent_id, folder.persistent_id}  # folder: one more child rule
    back = read_itl_bytes(out)
    assert len(back.playlists) == len(lib.playlists) + 1
    assert sum(p.folder for p in back.playlists) == sum(p.folder for p in lib.playlists)
    assert sum(p.smart for p in back.playlists) == sum(p.smart for p in lib.playlists)
    assert next(p for p in back.playlists if p.persistent_id == new.persistent_id).parent_persistent_id \
        == folder.persistent_id


def read_itl_bytes(raw: bytes) -> Library:
    from pytuneslib.itl.reader import to_library

    return to_library(parse_itl(raw))


def test_folder_rules_follow_moves_and_removals():
    from pytuneslib.itl.folders import criteria_children

    doc = ItlDocument(_raw())
    rules = lambda pid: criteria_children(doc.playlist(pid).smart_criteria)  # noqa: E731
    assert rules("00000000000000F0") == ["00000000000000C1"]
    f2 = doc.add_playlist("Folder 2", folder=True)
    assert rules(f2.persistent_id) == [] and doc.playlist(f2.persistent_id).folder
    doc.update_playlist("00000000000000C2", parent=f2.persistent_id)
    doc.update_playlist("00000000000000C1", parent=f2.persistent_id)
    assert rules("00000000000000F0") == []
    assert rules(f2.persistent_id) == ["00000000000000C2", "00000000000000C1"]
    doc.remove_playlist("00000000000000C2")
    assert rules(f2.persistent_id) == ["00000000000000C1"]


def test_sample_folder_rules_regenerate_byte_identical(sample_raw):
    """Our folder rule generator reproduces every folder of a real iTunes library byte for byte."""
    from pytuneslib.itl.folders import FOLDER_SMART_INFO, criteria_children, folder_criteria

    lib = read_itl_bytes(sample_raw)
    folders = [p for p in lib.playlists if p.folder]
    assert folders
    for f in folders:
        kids = [p.persistent_id for p in lib.playlists if p.parent_persistent_id == f.persistent_id]
        assert f.smart_info == FOLDER_SMART_INFO
        assert sorted(criteria_children(f.smart_criteria)) == sorted(kids)
        assert folder_criteria(criteria_children(f.smart_criteria)) == f.smart_criteria



def _new(**kw) -> Track:
    base = dict(track_id=0, location=r"C:\M\new.mp3", name="New", artist="Hi-Lo", album="Zeta", size=9,
                total_time=9, date_modified=D0, date_added=D0, kind="MPEG audio file")
    return Track(**base | kw)


def _check_add(raw: bytes, track: Track, playlist: str, new_albums: int, new_artists: int) -> None:
    old, doc = parse_itl(raw), ItlDocument(raw)
    added = doc.add_track(track, playlists=[playlist])
    out = doc.to_bytes()
    itl, lib = parse_itl(out), read_itl_bytes(out)
    for typ, tag, extra in ((C.SEC_TRACKS, "htim", 1), (C.SEC_ALBUMS, "haim", new_albums),
                            (C.SEC_ARTISTS, "hiim", new_artists)):
        a, b = old.section(typ).items(tag), itl.section(typ).items(tag)
        assert len(b) == len(a) + extra
        assert [_bytes(c) for c in b[:len(a)]] == [_bytes(c) for c in a]
    same = _sections(raw).keys() - {C.SEC_TRACKS, C.SEC_ALBUMS, C.SEC_ARTISTS, C.SEC_PLAYLISTS}
    assert {k: _sections(out)[k] for k in same} == {k: _sections(raw)[k] for k in same}
    assert out[:0x44] == raw[:8] + out[8:12] + raw[12:0x44]  # only the file length
    for offset, typ, tag in ((0x44, C.SEC_TRACKS, "htim"), (0x4C, C.SEC_ALBUMS, "haim"),
                             (0x54, C.SEC_ARTISTS, "hiim")):
        n = len(itl.section(typ).items(tag))
        assert int.from_bytes(itl.header[offset:offset + 4], "big") == n
        assert itl.section(C.SEC_HDFM).chunks[0].u32(offset) == n
    assert [t for t in lib.tracks if t.persistent_id == track.persistent_id] == [added]
    touched = {p.persistent_id for p in lib.playlists if added.track_id in p.track_ids}
    assert touched == {playlist} | {p.persistent_id for p in lib.playlists
                                    if p.master or p.distinguished_kind in (4, 65)}
    before = _hpims(raw)
    assert all(b == before[pid] for pid, b in _hpims(out).items() if pid not in touched)
    # a string-pool id names one string only, or iTunes shows another record's artist/album
    pools: dict[tuple, set] = {}
    for typ, owner in ((C.SEC_TRACKS, "htim"), (C.SEC_ALBUMS, "haim"), (C.SEC_ARTISTS, "hiim")):
        for k in (k for c in itl.section(typ).chunks for k in c.kids("hohm")):
            if k.hohm_type not in (11, 13) and (s := C.hohm_string(k)) is not None:
                pool = _POOLS.get(k.hohm_type, f"{owner}:{k.hohm_type}")
                pools.setdefault((pool, k.u32(16)), set()).add(s)
    assert all(len(v) == 1 for v in pools.values())
    ids = [c.u32(0x10) for s in itl.sections for c in s.chunks or [] if c.tag in ("htim", "haim", "hiim")]
    assert len(ids) == len(set(ids))


def _bytes(c: C.Chunk) -> bytes:
    return bytes(c.head) + b"".join(bytes(k.head) for k in c.children)


def test_add_track_reuses_album_and_artist_ignoring_case():
    doc = ItlDocument(_raw())
    doc.add_track(_new(artist="HI-LO", album="ZETA", location=r"C:\M\a.mp3"))
    raw = doc.to_bytes()
    _check_add(raw, _new(), "00000000000000C2", 0, 0)
    _check_add(raw, _new(artist="Otro", album="Distinto"), "00000000000000C2", 1, 1)


def test_add_tracks_to_an_empty_library():
    doc = ItlDocument(itl_bytes(Library(date=D0)))
    added = [doc.add_track(_new(location=rf"C:\M\{i}.mp3", name=f"N{i}", artist=a, album=None))
             for i, a in enumerate(("Uno", "UNO", None, None))]
    lib = read_itl_bytes(doc.to_bytes())
    assert lib.tracks == added and [p.track_ids for p in lib.playlists if p.master] == [[t.track_id for t in added]]
    itl = parse_itl(doc.to_bytes())
    assert len(itl.section(C.SEC_ARTISTS).items("hiim")) == 3  # tracks without artist are never merged


def test_add_track_rejects_duplicates_and_special_playlists():
    doc = ItlDocument(_raw())
    added = doc.add_track(_new())
    for bad in (_new(location=r"c:\m\NEW.mp3"), _new(location=r"C:\M\b.mp3", persistent_id=added.persistent_id)):
        with pytest.raises(ValueError):
            doc.add_track(bad)
    with pytest.raises(ValueError):
        doc.add_track(_new(location=r"C:\M\c.mp3"), playlists=["00000000000000F0"])
    assert len(doc.library.tracks) == 5


def test_sample_add_track(sample_raw):
    lib = read_itl_bytes(sample_raw)
    target = next(p for p in lib.playlists if not (p.master or p.folder or p.smart or p.distinguished_kind))
    known = next(t for t in lib.tracks if t.album and t.album_artist)
    _check_add(sample_raw, _new(artist=known.artist, album_artist=known.album_artist, album=known.album,
                                compilation=known.compilation), target.persistent_id, 0, 0)
    _check_add(sample_raw, _new(artist="Ártista nunca visto", album="Álbum 例"), target.persistent_id, 1, 1)
