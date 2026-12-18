"""
Acquire actual OpenStreetMap vector road network data for Visakhapatnam localities.
Data source: OpenStreetMap contributors, ODbL 1.0 license.
"""

import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

LOCALITIES = [
    {
        "area_id": "AREA-VSP-SIRIPURAM",
        "area_name": "Siripuram",
        "division_id": "VISAKHAPATNAM-CENTRAL",
        "min_lat": 17.718000,
        "max_lat": 17.728000,
        "min_lon": 83.310000,
        "max_lon": 83.325000,
    },
    {
        "area_id": "AREA-VSP-WALTAIR",
        "area_name": "Waltair Uplands",
        "division_id": "VISAKHAPATNAM-CENTRAL",
        "min_lat": 17.725000,
        "max_lat": 17.738000,
        "min_lon": 83.320000,
        "max_lon": 83.335000,
    },
    {
        "area_id": "AREA-VSP-MADHURAWADA",
        "area_name": "Madhurawada",
        "division_id": "VISAKHAPATNAM-NORTH",
        "min_lat": 17.790000,
        "max_lat": 17.820000,
        "min_lon": 83.340000,
        "max_lon": 83.370000,
    },
    {
        "area_id": "AREA-VSP-MVP",
        "area_name": "MVP Colony",
        "division_id": "VISAKHAPATNAM-NORTH",
        "min_lat": 17.735000,
        "max_lat": 17.755000,
        "min_lon": 83.325000,
        "max_lon": 83.345000,
    },
    {
        "area_id": "AREA-VSP-GAJUWAKA",
        "area_name": "Gajuwaka",
        "division_id": "VISAKHAPATNAM-SOUTH",
        "min_lat": 17.680000,
        "max_lat": 17.710000,
        "min_lon": 83.190000,
        "max_lon": 83.230000,
    },
    {
        "area_id": "AREA-VSP-KURMANNAPALEM",
        "area_name": "Kurmannapalem",
        "division_id": "VISAKHAPATNAM-SOUTH",
        "min_lat": 17.670000,
        "max_lat": 17.695000,
        "min_lon": 83.150000,
        "max_lon": 83.190000,
    },
]

ENDPOINTS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
]

def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0)**2
    return 2.0 * R * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

def fetch_roads_for_box(min_lat: float, min_lon: float, max_lat: float, max_lon: float):
    query = f"""[out:json][timeout:25];
(
  way["highway"~"primary|secondary|tertiary|residential|unclassified|living_street"]({min_lat},{min_lon},{max_lat},{max_lon});
);
out geom;
"""
    last_err = None
    for endpoint in ENDPOINTS:
        for attempt in range(2):
            try:
                print(f"    Trying {endpoint} (attempt {attempt+1})...")
                req = urllib.request.Request(
                    endpoint,
                    data=query.encode("utf-8"),
                    headers={"User-Agent": "TechBharat-Utility-GIS/1.0"}
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except Exception as e:
                last_err = e
                print(f"    Failed ({type(e).__name__}): {e}")
                time.sleep(2.0)
    raise RuntimeError(f"All Overpass endpoints failed: {last_err}")

def acquire_all_roads():
    out_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend", "app", "data"))
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "osm_roads_visakhapatnam.json")

    existing_data = {}
    if os.path.exists(out_path):
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                existing_data = json.load(f)
        except Exception:
            existing_data = {}

    localities_dict = existing_data.get("localities", {})

    output = {
        "metadata": {
            "source": "OpenStreetMap contributors",
            "license": "ODbL 1.0 (Open Database License)",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "target_city": "Visakhapatnam, Andhra Pradesh, India",
            "localities_covered": len(LOCALITIES),
        },
        "localities": localities_dict,
    }

    for loc in LOCALITIES:
        area_id = loc["area_id"]
        area_name = loc["area_name"]
        if area_id in localities_dict and localities_dict[area_id].get("road_count", 0) > 20:
            print(f"Skipping {area_name} ({area_id}) - already cached with {localities_dict[area_id]['road_count']} roads.")
            continue

        print(f"Fetching road network for {area_name} ({area_id})...")
        raw_data = fetch_roads_for_box(
            loc["min_lat"], loc["min_lon"], loc["max_lat"], loc["max_lon"]
        )
        elements = raw_data.get("elements", [])
        print(f"  Received {len(elements)} raw way elements.")

        roads_list = []
        loc_km = 0.0
        for el in elements:
            if el.get("type") != "way" or "geometry" not in el:
                continue
            geom = el["geometry"]
            if len(geom) < 2:
                continue
            tags = el.get("tags", {})
            coords = [[round(pt["lat"], 6), round(pt["lon"], 6)] for pt in geom]
            
            line_m = 0.0
            for i in range(len(coords) - 1):
                line_m += haversine_distance_m(
                    coords[i][0], coords[i][1],
                    coords[i+1][0], coords[i+1][1]
                )
            
            loc_km += line_m / 1000.0
            roads_list.append({
                "osm_id": el["id"],
                "name": tags.get("name", "Unnamed Street"),
                "highway": tags.get("highway", "residential"),
                "surface": tags.get("surface", "paved"),
                "length_m": round(line_m, 2),
                "coordinates": coords,
            })

        print(f"  Processed {len(roads_list)} valid road polylines ({loc_km:.2f} km total length).")

        localities_dict[area_id] = {
            "area_id": area_id,
            "area_name": area_name,
            "division_id": loc["division_id"],
            "bounds": [loc["min_lat"], loc["min_lon"], loc["max_lat"], loc["max_lon"]],
            "road_count": len(roads_list),
            "total_length_km": round(loc_km, 2),
            "roads": roads_list,
        }

        # Save incrementally
        output["localities"] = localities_dict
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=2)

        time.sleep(2.0)

    total_roads = sum(loc_data.get("road_count", 0) for loc_data in localities_dict.values())
    total_km = sum(loc_data.get("total_length_km", 0.0) for loc_data in localities_dict.values())

    output["metadata"]["total_road_segments"] = total_roads
    output["metadata"]["total_road_network_km"] = round(total_km, 2)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print(f"\n=======================================================")
    print(f"Successfully cached {total_roads} road segments ({total_km:.2f} km) across {len(LOCALITIES)} localities!")
    print(f"Destination: {out_path}")
    print(f"=======================================================")

if __name__ == "__main__":
    acquire_all_roads()
