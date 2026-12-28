from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.adapters.db import set_system_bypass
from app.scripts.seed_demo import BLR01_FLOOR_ID, BLR01_ID, BLR01_TABLES, BLR02_ID


@pytest_asyncio.fixture(autouse=True)
async def _clean_blr01_floor_versions(test_engine: AsyncEngine):
    """Ensure BLR-01 starts from its single seeded PUBLISHED floor (no leftover drafts from prior runs)."""
    async def _cleanup() -> None:
        async with AsyncSession(test_engine) as s:
            async with s.begin():
                await set_system_bypass(s)
                await s.execute(
                    text(
                        """
                        DELETE FROM combination_members
                        WHERE outlet_id = :oid AND combination_id IN (
                            SELECT id FROM combinations WHERE outlet_id = :oid AND floor_version_id != :fid
                        )
                        """
                    ),
                    {"oid": BLR01_ID, "fid": BLR01_FLOOR_ID},
                )
                await s.execute(
                    text("DELETE FROM combinations WHERE outlet_id = :oid AND floor_version_id != :fid"),
                    {"oid": BLR01_ID, "fid": BLR01_FLOOR_ID},
                )
                await s.execute(
                    text("DELETE FROM tables WHERE outlet_id = :oid AND floor_version_id != :fid"),
                    {"oid": BLR01_ID, "fid": BLR01_FLOOR_ID},
                )
                await s.execute(
                    text("DELETE FROM sections WHERE outlet_id = :oid AND floor_version_id != :fid"),
                    {"oid": BLR01_ID, "fid": BLR01_FLOOR_ID},
                )
                await s.execute(
                    text("DELETE FROM floor_versions WHERE outlet_id = :oid AND id != :fid"),
                    {"oid": BLR01_ID, "fid": BLR01_FLOOR_ID},
                )
                await s.execute(
                    text("UPDATE floor_versions SET status = 'PUBLISHED' WHERE outlet_id = :oid AND id = :fid"),
                    {"oid": BLR01_ID, "fid": BLR01_FLOOR_ID},
                )
                for lbl, pid in BLR01_TABLES.items():
                    await s.execute(
                        text("UPDATE physical_tables SET label = :lbl WHERE outlet_id = :oid AND id = :pid"),
                        {"oid": BLR01_ID, "pid": pid, "lbl": lbl},
                    )
                await s.execute(
                    text("DELETE FROM physical_tables WHERE outlet_id = :oid AND NOT (id = ANY(:pids))"),
                    {"oid": BLR01_ID, "pids": list(BLR01_TABLES.values())},
                )

    await _cleanup()
    yield
    await _cleanup()

# Minimal valid 1x1 transparent PNG data URL
TINY_PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


async def _login(client: AsyncClient, outlet_code: str, role: str) -> dict[str, str]:
    client.cookies.clear()
    r = await client.post("/v1/auth/demo-login", json={"outlet_code": outlet_code, "role": role})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['session_token']}"}


@pytest.mark.asyncio
async def test_r5_multifloor_draft_metadata_and_image_validation(client: AsyncClient) -> None:
    mgr = await _login(client, "BLR-01", "manager")

    # Fetch base draft from published floor
    base = await client.get(f"/v1/outlets/{BLR01_ID}/floor-draft", headers=mgr)
    assert base.status_code == 200, base.text
    bdata = base.json()
    assert bdata["published_version_number"] >= 1
    assert len(bdata["tables"]) >= 4

    # Invalid background MIME rejected
    bad_mime = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-mime-{uuid4()}"},
        json={
            "sections": bdata["sections"],
            "tables": bdata["tables"],
            "combinations": bdata["combinations"],
            "layout_metadata": {
                "floors": ["Ground Floor", "Rooftop"],
                "elements": [],
                "background_image": {"data_url": "data:image/svg+xml;base64,PHN2Zz4=", "opacity": 0.4},
            },
        },
    )
    assert bad_mime.status_code == 422
    assert bad_mime.json()["error"]["code"] == "INVALID_BACKGROUND_IMAGE_TYPE"

    # Oversized background image rejected (> 2.8M base64 chars)
    oversized = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-big-{uuid4()}"},
        json={
            "sections": bdata["sections"],
            "tables": bdata["tables"],
            "combinations": bdata["combinations"],
            "layout_metadata": {
                "floors": ["Ground Floor"],
                "elements": [],
                "background_image": {"data_url": f"data:image/png;base64,{'A' * 2_850_000}", "opacity": 0.4},
            },
        },
    )
    assert oversized.status_code == 422
    assert oversized.json()["error"]["code"] == "BACKGROUND_IMAGE_TOO_LARGE"

    # Valid multi-floor draft with shapes, rotation, min_party_size, non-bookable element & PNG trace
    tables = [dict(t) for t in bdata["tables"]]
    tables[0]["shape"] = "circle"
    tables[0]["rotation"] = 45
    tables[0]["min_party_size"] = 1
    tables[0]["floor_name"] = "Ground Floor"
    tables.append(
        {
            "is_new": True,
            "label": "R1",
            "section_code": bdata["sections"][0]["code"],
            "floor_name": "Rooftop",
            "seats": 6,
            "min_party_size": 2,
            "shape": "booth",
            "rotation": 15,
            "x": 120,
            "y": 140,
            "width": 120,
            "height": 76,
            "verified_features": [],
            "optional_attributes": ["rooftop"],
            "active": True,
            "locked": False,
            "notes": "Corner booth",
        }
    )

    saved = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-save-{uuid4()}"},
        json={
            "sections": bdata["sections"],
            "tables": tables,
            "combinations": bdata["combinations"],
            "layout_metadata": {
                "floors": ["Ground Floor", "Rooftop"],
                "elements": [
                    {
                        "id": "el-ent-1",
                        "category": "structural",
                        "kind": "entrance",
                        "label": "Main Entrance",
                        "floor_name": "Ground Floor",
                        "x": 200,
                        "y": 20,
                        "width": 100,
                        "height": 28,
                        "rotation": 0,
                        "layer_order": 1,
                        "locked": False,
                    }
                ],
                "background_image": {
                    "data_url": TINY_PNG,
                    "opacity": 0.35,
                    "x": 0,
                    "y": 0,
                    "scale": 1,
                    "locked": True,
                },
            },
        },
    )
    assert saved.status_code == 200, saved.text
    sdata = saved.json()
    assert sdata["draft_revision"] == 1

    # Reload draft & verify persisted metadata
    reloaded = await client.get(f"/v1/outlets/{BLR01_ID}/floor-draft", headers=mgr)
    assert reloaded.status_code == 200
    rdata = reloaded.json()
    assert rdata["has_saved_draft"] is True
    assert rdata["layout_metadata"]["floors"] == ["Ground Floor", "Rooftop"]
    assert len(rdata["layout_metadata"]["elements"]) == 1
    assert rdata["layout_metadata"]["background_image"]["data_url"] == TINY_PNG
    r1 = next(t for t in rdata["tables"] if t["label"] == "R1")
    assert r1["shape"] == "booth" and r1["rotation"] == 15 and r1["min_party_size"] == 2

    # Concurrent draft conflict: stale expected_draft_revision -> 409 DRAFT_CONFLICT
    stale = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-stale-{uuid4()}"},
        json={
            "sections": rdata["sections"],
            "tables": rdata["tables"],
            "combinations": rdata["combinations"],
            "expected_draft_revision": 999,
        },
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "DRAFT_CONFLICT"


@pytest.mark.asyncio
async def test_r5_rename_duplicate_identity_and_publish_protection(client: AsyncClient) -> None:
    mgr = await _login(client, "BLR-01", "manager")
    base = (await client.get(f"/v1/outlets/{BLR01_ID}/floor-draft", headers=mgr)).json()
    t2_pid = str(BLR01_TABLES["T2"])
    t3_pid = str(BLR01_TABLES["T3"])

    # 1. Duplicate physical_table_id rejected
    dup_tables = [dict(t) for t in base["tables"]]
    dup_tables.append({**dup_tables[0], "label": "T99"})
    dup_res = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-duppid-{uuid4()}"},
        json={"sections": base["sections"], "tables": dup_tables, "combinations": []},
    )
    assert dup_res.status_code == 422
    assert dup_res.json()["error"]["code"] == "DUPLICATE_PHYSICAL_TABLE"

    # 2. Removing active occupied session table T3 blocks publish preview
    without_t3 = [t for t in base["tables"] if str(t.get("physical_table_id")) != t3_pid]
    s1 = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-not3-{uuid4()}"},
        json={"sections": base["sections"], "tables": without_t3, "combinations": []},
    )
    assert s1.status_code == 200, s1.text
    prev_blocked = await client.post(f"/v1/outlets/{BLR01_ID}/floor-draft/preview", headers=mgr)
    assert prev_blocked.status_code == 200, prev_blocked.text
    assert prev_blocked.json()["can_publish"] is False
    assert any("T3" in err for err in prev_blocked.json()["blocking_errors"])

    # 3. Removing verified step_free from protected booking table T2 blocks publish
    bad_t2 = [dict(t) for t in base["tables"]]
    for t in bad_t2:
        if str(t.get("physical_table_id")) == t2_pid:
            t["verified_features"] = []
    s2 = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-badt2-{uuid4()}"},
        json={"sections": base["sections"], "tables": bad_t2, "combinations": []},
    )
    assert s2.status_code == 200, s2.text
    prev_t2 = await client.post(f"/v1/outlets/{BLR01_ID}/floor-draft/preview", headers=mgr)
    assert prev_t2.json()["can_publish"] is False
    assert any("step_free" in err for err in prev_t2.json()["blocking_errors"])

    # 4. Rename T1 label preserving physical_table_id + add T5 (is_new=True) -> valid publish
    good_tables = [dict(t) for t in base["tables"]]
    t1_orig_pid = None
    for t in good_tables:
        if t["label"] == "T1":
            t1_orig_pid = t["physical_table_id"]
            t["label"] = "T1A"
    good_tables.append(
        {
            "is_new": True,
            "label": "T5",
            "section_code": base["sections"][0]["code"],
            "floor_name": "Ground Floor",
            "seats": 4,
            "min_party_size": 1,
            "shape": "square",
            "rotation": 0,
            "x": 420,
            "y": 140,
            "width": 88,
            "height": 80,
            "verified_features": [],
            "optional_attributes": [],
            "active": True,
            "locked": False,
        }
    )
    s3 = await client.put(
        f"/v1/outlets/{BLR01_ID}/floor-draft",
        headers={**mgr, "Idempotency-Key": f"r5-good-{uuid4()}"},
        json={"sections": base["sections"], "tables": good_tables, "combinations": base["combinations"]},
    )
    assert s3.status_code == 200, s3.text
    d_id = s3.json()["draft_id"]
    d_rev = s3.json()["draft_revision"]

    prev_ok = await client.post(f"/v1/outlets/{BLR01_ID}/floor-draft/preview", headers=mgr)
    assert prev_ok.status_code == 200
    assert prev_ok.json()["can_publish"] is True
    assert any(t["label"] == "T5" for t in prev_ok.json()["tables_added"])

    # Stale draft_revision on publish -> 409 DRAFT_CONFLICT
    stale_pub = await client.post(
        f"/v1/outlets/{BLR01_ID}/publish",
        headers={**mgr, "Idempotency-Key": f"r5-spub-{uuid4()}"},
        json={"draft_id": d_id, "expected_draft_revision": d_rev + 5},
    )
    assert stale_pub.status_code == 409
    assert stale_pub.json()["error"]["code"] == "DRAFT_CONFLICT"

    # Exact publish succeeds and updates live /floor
    ok_pub = await client.post(
        f"/v1/outlets/{BLR01_ID}/publish",
        headers={**mgr, "Idempotency-Key": f"r5-pub-{uuid4()}"},
        json={"draft_id": d_id, "expected_draft_revision": d_rev},
    )
    assert ok_pub.status_code == 200, ok_pub.text
    live = (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=mgr)).json()
    live_labels = {t["label"] for t in live["tables"]}
    assert "T5" in live_labels and "T1A" in live_labels
    t1a = next(t for t in live["tables"] if t["label"] == "T1A")
    assert t1a["id"] == t1_orig_pid

    # Version history lists PUBLISHED + ARCHIVED; restore archived version into draft without changing live floor
    hist = await client.get(f"/v1/outlets/{BLR01_ID}/floor-versions", headers=mgr)
    assert hist.status_code == 200, hist.text
    versions = hist.json()["versions"]
    archived = next(v for v in versions if v["status"] == "ARCHIVED")
    rest = await client.post(
        f"/v1/outlets/{BLR01_ID}/floor-versions/{archived['id']}/restore",
        headers={**mgr, "Idempotency-Key": f"r5-rest-{uuid4()}"},
    )
    assert rest.status_code == 200, rest.text
    live_after = (await client.get(f"/v1/outlets/{BLR01_ID}/floor", headers=mgr)).json()
    assert "T5" in {t["label"] for t in live_after["tables"]}


@pytest.mark.asyncio
async def test_r5_cross_outlet_isolation(client: AsyncClient) -> None:
    mgr2 = await _login(client, "BLR-02", "manager")
    assert (await client.get(f"/v1/outlets/{BLR01_ID}/floor-draft", headers=mgr2)).status_code == 403
    assert (await client.post(f"/v1/outlets/{BLR01_ID}/floor-draft/preview", headers=mgr2)).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR01_ID}/floor-versions", headers=mgr2)).status_code == 403
    assert (
        await client.put(
            f"/v1/outlets/{BLR01_ID}/floor-draft",
            headers={**mgr2, "Idempotency-Key": f"r5-iso-{uuid4()}"},
            json={"sections": [{"code": "M", "name": "M"}], "tables": []},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/v1/outlets/{BLR01_ID}/publish",
            headers={**mgr2, "Idempotency-Key": f"r5-isopub-{uuid4()}"},
        )
    ).status_code == 403
    assert (await client.get(f"/v1/outlets/{BLR02_ID}/floor-draft", headers=mgr2)).status_code == 200
