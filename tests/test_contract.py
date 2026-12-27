import os, sys
sys.path.insert(0,os.path.join(os.path.dirname(__file__),"..","backend"))
from fastapi.testclient import TestClient
from app import app
client=TestClient(app)
def token():
    return client.post("/api/eval/token",json={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}).json()["token"]
def test_health():
    r=client.get("/health"); assert r.status_code==200 and r.json()["dishes"]==3000
def test_menu_safety():
    t=token(); r=client.get("/api/restaurants/R001/menu",headers={"Authorization":"Bearer "+t})
    assert r.status_code==200
    assert all("peanut" not in d["allergens"] and d["veg_type"]=="veg" for d in r.json()["dishes"])
def test_preview_requires_nonempty_cart():
    t=token(); r=client.post("/api/orders/preview",headers={"Authorization":"Bearer "+t})
    assert r.status_code==400
def test_auth_required():
    assert client.get("/api/cart").status_code==401
