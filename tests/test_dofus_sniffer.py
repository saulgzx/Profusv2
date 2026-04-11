from profus.ingestion.dofus_sniffer import DofusSniffer
from profus.ipc.ws_server import _build_flat_snapshot
from profus.domain.state import RuntimeState


def _make_sniffer():
    received = []

    def on_event(event_type: str, data: dict) -> None:
        received.append((event_type, data))

    return DofusSniffer(on_event=on_event, debug_mode=True), received


def test_parse_sc_emits_spell_cooldown():
    sniffer, received = _make_sniffer()
    sniffer.set_my_actor_id("12345")

    sniffer._parse_message("SC197;3")

    assert received[-1][0] == "spell_cooldown"
    assert received[-1][1]["spell_id"] == 197
    assert received[-1][1]["turns_remaining"] == 3
    assert received[-1][1]["actor_id"] == "12345"


def test_parse_gic_with_actor_entries_keeps_fighters_and_cells():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GIC|123;185;3|456;301;1")

    event_type, data = received[-1]
    assert event_type == "arena_state"
    assert data["cells"] == [185, 301]
    assert data["fighters"][0]["actor_id"] == "123"
    assert data["fighters"][1]["cell_id"] == 301


def test_split_next_message_supports_newline_delimiter():
    split = DofusSniffer._split_next_message(b"GTS|123\nrest")
    assert split == (b"GTS|123", b"rest")


def test_flat_snapshot_merges_diagnostics():
    snap = _build_flat_snapshot(
        RuntimeState.initial(),
        {
            "sniffer_running": True,
            "sniffer_packets_captured": 12,
            "sniffer_recent_events": [{"event_type": "turn_start", "summary": "actor=1", "ts": 1.0}],
        },
    )

    assert snap["sniffer_running"] is True
    assert snap["sniffer_packets_captured"] == 12
    assert snap["sniffer_recent_events"][0]["event_type"] == "turn_start"


def test_parse_gm_add_classifies_player():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GM+390;5;0;22240;Eltrespiernas;10;100^100;0")

    assert received[0][0] == "map_actor"
    assert received[0][1]["entity_kind"] == "player"
    assert received[0][1]["actor_id"] == "22240"
    assert received[1][0] == "fighter_moved"
    assert received[1][1]["actor_id"] == "22240"
    assert received[1][1]["cell_id"] == 390


def test_parse_gm_add_classifies_npc():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GM+123;2;0;845;9001;1010;0;0")

    assert received[0][0] == "map_actor"
    assert received[0][1]["entity_kind"] == "npc"
    assert received[0][1]["actor_id"] == "845"
    assert received[1][0] == "fighter_moved"
    assert received[1][1]["cell_id"] == 123


def test_parse_gm_add_classifies_mob_group():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GM+18;1;0;-1;48,61,101,59;-3;1569^90;8,2,12,3")

    assert received[0][0] == "map_actor"
    assert received[0][1]["entity_kind"] == "mob_group"
    assert received[0][1]["template_ids"] == [48, 61, 101, 59]
    assert received[1][0] == "fighter_moved"
    assert received[1][1]["cell_id"] == 18


def test_parse_ga_zero_emits_fighter_moved():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GA;0;123;22240;aak")

    assert received[0][0] == "fighter_moved"
    assert received[0][1]["actor_id"] == "22240"
    assert isinstance(received[0][1]["cell_id"], int)


def test_parse_ga_one_emits_fighter_moved():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GA;1;22240;aak")

    assert received[0][0] == "fighter_moved"
    assert received[0][1]["actor_id"] == "22240"
    assert isinstance(received[0][1]["cell_id"], int)


def test_parse_ga_one_without_semicolon_after_prefix_emits_fighter_moved():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GA1;22240;aak")

    assert received[0][0] == "fighter_moved"
    assert received[0][1]["actor_id"] == "22240"
    assert isinstance(received[0][1]["cell_id"], int)


def test_parse_ga_zero_without_semicolon_after_prefix_emits_fighter_moved():
    sniffer, received = _make_sniffer()

    sniffer._parse_message("GA0;123;22240;aak")

    assert received[0][0] == "fighter_moved"
    assert received[0][1]["actor_id"] == "22240"
    assert isinstance(received[0][1]["cell_id"], int)


def test_parse_gm_plus_batch_emits_all_entries():
    sniffer, received = _make_sniffer()

    sniffer._parse_message(
        "GM+390;5;0;22240;Eltrespiernas;10;100^100;0|+109;1;0;16812;Birtz;3^0A^100;0,0,0"
    )

    map_actor_ids = [data["actor_id"] for event_type, data in received if event_type == "map_actor"]
    moved_cells = [data["cell_id"] for event_type, data in received if event_type == "fighter_moved"]

    assert map_actor_ids == ["22240", "16812"]
    assert moved_cells == [390, 109]
