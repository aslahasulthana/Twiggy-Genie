"""Remote MCP server. Run separately with: python mcp_server.py
The MCP tools call the same HTTP API used by the web client. Supply a bearer token
using the MCP client's Authorization header. The API owns authentication and safety.
"""
import os, httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

API = os.getenv("TWIGGY_API", "http://127.0.0.1:8000")
mcp = FastMCP("Twiggy Genie", host="0.0.0.0", port=8001, stateless_http=True)

def request(method, path, token, **kwargs):
    headers={"Authorization":f"Bearer {token}"}
    with httpx.Client(base_url=API, timeout=20) as client:
        response=client.request(method,path,headers=headers,**kwargs)
        response.raise_for_status()
        return response.json()

@mcp.tool()
def search_restaurants(token: str, city: str="", cuisine: str="", min_rating: float=0, max_price: int=4) -> dict:
    """Find open restaurants in the user's city, respecting saved diet and allergen profile."""
    return request("GET","/api/restaurants",token,params={"city":city or None,"cuisine":cuisine or None,"min_rating":min_rating,"max_price":max_price})

@mcp.tool()
def get_menu(token: str, restaurant_id: str) -> dict:
    """Get dishes that are safe for the authenticated user's saved diet and allergens."""
    return request("GET",f"/api/restaurants/{restaurant_id}/menu",token)

@mcp.tool()
def add_to_cart(token: str, dish_id: str, quantity: int=1) -> dict:
    """Add a safe dish to the authenticated user's cart."""
    return request("POST","/api/cart/items",token,json={"dish_id":dish_id,"quantity":quantity})

@mcp.tool()
def view_cart(token: str) -> dict:
    """View the authenticated user's cart."""
    return request("GET","/api/cart",token)

@mcp.tool()
def preview_order(token: str) -> dict:
    """Create a five-minute confirmation ID. Required before place_order."""
    return request("POST","/api/orders/preview",token)

@mcp.tool()
def place_order(token: str, confirmation_id: str) -> dict:
    """Place an order only using a valid, unexpired preview confirmation ID."""
    return request("POST","/api/orders/place",token,params={"confirmation_id":confirmation_id})

@mcp.tool()
def track_order(token: str, order_id: str) -> dict:
    """Advance and return the simulated order status."""
    return request("GET",f"/api/orders/{order_id}/track",token)

@mcp.tool()
def cancel_order(token: str, order_id: str) -> dict:
    """Cancel an order if it is still in PLACED or ACCEPTED status."""
    return request("POST",f"/api/orders/{order_id}/cancel",token)

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
