import json
import os
import math
import secrets
import hashlib
import time
import re

from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, Field

from sqlalchemy import (
    create_engine,
    Column,
    String,
    Integer,
    DateTime,
    Text
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session


# ============================================================
# 1. PROJECT CONFIGURATION
# ============================================================

BASE = Path(__file__).resolve().parent.parent

DATA = BASE / "source_dataset" / "twiggy_genie_v1"

engine = create_engine(
    "sqlite:///./twiggy_genie.db",
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False
)

Base = declarative_base()


# ============================================================
# 2. DATABASE MODELS
# ============================================================

class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True)
    email = Column(String, unique=True, index=True)
    password = Column(String)

    diet = Column(String, default="veg")
    allergens = Column(Text, default="[]")

    city = Column(String, default="Bengaluru")
    budget = Column(Integer, default=500)
    address = Column(String, default="")


class CartLine(Base):
    __tablename__ = "cart_lines"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True)
    dish_id = Column(String)
    quantity = Column(Integer, default=1)


class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True)

    status = Column(String, default="PLACED")
    total = Column(Integer)
    items = Column(Text)

    created_at = Column(DateTime, default=datetime.utcnow)


class Preview(Base):
    __tablename__ = "previews"

    id = Column(String, primary_key=True)
    user_id = Column(String, index=True)

    total = Column(Integer)
    items = Column(Text)
    expires_at = Column(DateTime)


Base.metadata.create_all(engine)


# ============================================================
# 3. DATABASE DEPENDENCY
# ============================================================

def db():
    session = SessionLocal()

    try:
        yield session
    finally:
        session.close()


# ============================================================
# 4. LOAD DATASET
# ============================================================

def read_json(name):

    file_path = DATA / name

    if not file_path.exists():
        raise FileNotFoundError(
            f"Required dataset file not found: {file_path}"
        )

    with open(file_path, encoding="utf-8") as file:
        return json.load(file)


restaurants = {
    item["id"]: item
    for item in read_json("restaurants.json")
}

dishes = {
    item["id"]: item
    for item in read_json("dishes.json")
}

intents = read_json("intents.json")


# ============================================================
# 5. FASTAPI APPLICATION
# ============================================================

app = FastAPI(
    title="Twiggy Genie API",
    version="1.1.0",
    description="AI-assisted restaurant discovery and food ordering API"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


# ============================================================
# 6. PASSWORD AND TOKEN HELPERS
# ============================================================

def hash_password(password: str) -> str:
    """
    Hash passwords using PBKDF2 with a random salt.
    """

    salt = secrets.token_bytes(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        200000
    )

    return (
        "pbkdf2_sha256$"
        + salt.hex()
        + "$"
        + password_hash.hex()
    )


def verify_password(password: str, stored_password: str) -> bool:
    """
    Support new PBKDF2 hashes and older SHA-256 demo accounts.
    """

    if stored_password.startswith("pbkdf2_sha256$"):

        try:
            _, salt_hex, expected_hash = stored_password.split("$")

            salt = bytes.fromhex(salt_hex)

            actual_hash = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt,
                200000
            ).hex()

            return secrets.compare_digest(
                actual_hash,
                expected_hash
            )

        except (ValueError, TypeError):
            return False

    # Backward compatibility for existing demo accounts.
    legacy_hash = hashlib.sha256(
        password.encode("utf-8")
    ).hexdigest()

    return secrets.compare_digest(
        legacy_hash,
        stored_password
    )


def token_for(user_id):

    # Local competition/demo token.
    # Use signed tokens and a secure secret in production.

    raw = (
        f"{user_id}:"
        f"{os.getenv('TWIGGY_SECRET', 'local-development-secret')}"
    )

    return hashlib.sha256(raw.encode()).hexdigest()


def get_user(authorization: Optional[str], session: Session):

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Bearer token required"
        )

    token = authorization.split(" ", 1)[1]

    users = session.query(User).all()

    user = next(
        (
            item
            for item in users
            if secrets.compare_digest(
                token_for(item.id),
                token
            )
        ),
        None
    )

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Invalid token"
        )

    return user

bearer_scheme = HTTPBearer(auto_error=False)


def user_dep(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    session: Session = Depends(db)
):
    authorization = (
        f"Bearer {credentials.credentials}"
        if credentials
        else None
    )

    return get_user(authorization, session)

# ============================================================
# 7. REQUEST MODELS
# ============================================================

class Signup(BaseModel):

    email: str
    password: str = Field(min_length=6)

    diet: str = "veg"
    allergens: list[str] = Field(default_factory=list)

    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=0)

    address: str = ""


class Login(BaseModel):

    email: str
    password: str


class TokenRequest(BaseModel):

    diet: str
    allergens: list[str] = Field(default_factory=list)

    city: str
    budget: int = Field(default=500, ge=0)


class AddItem(BaseModel):

    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)


class ChatRequest(BaseModel):

    message: str = Field(min_length=1, max_length=2000)


# ============================================================
# 8. COMMON HELPERS
# ============================================================

SUPPORTED_DIETS = (
    "veg",
    "jain",
    "eggetarian",
    "nonveg"
)


def validate_diet(diet):

    if diet not in SUPPORTED_DIETS:
        raise HTTPException(
            status_code=422,
            detail="Unsupported diet preference"
        )


def profile(user):

    return {
        "id": user.id,
        "email": user.email,
        "diet": user.diet,
        "allergens": json.loads(user.allergens),
        "city": user.city,
        "budget": user.budget,
        "address": user.address
    }


def restaurant_for(dish):

    return restaurants[dish["restaurant_id"]]


# ============================================================
# 9. HEALTH CHECK
# ============================================================

@app.get("/health")
def health():

    return {
        "status": "ok",
        "restaurants": len(restaurants),
        "dishes": len(dishes)
    }


# ============================================================
# 10. AUTHENTICATION
# ============================================================

@app.post("/api/auth/signup")
def signup(x: Signup, session: Session = Depends(db)):

    email = x.email.strip().lower()

    if session.query(User).filter_by(email=email).first():
        raise HTTPException(
            status_code=409,
            detail="Email already registered"
        )

    validate_diet(x.diet)

    user = User(
        id=secrets.token_hex(8),
        email=email,
        password=hash_password(x.password),
        diet=x.diet,
        allergens=json.dumps(x.allergens),
        city=x.city,
        budget=x.budget,
        address=x.address
    )

    session.add(user)
    session.commit()
    session.refresh(user)

    return {
        "token": token_for(user.id),
        "user": profile(user)
    }


@app.post("/api/auth/login")
def login(x: Login, session: Session = Depends(db)):

    user = session.query(User).filter_by(
        email=x.email.strip().lower()
    ).first()

    if not user or not verify_password(x.password, user.password):
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password"
        )

    # Upgrade an older demo password hash after successful login.
    if not user.password.startswith("pbkdf2_sha256$"):
        user.password = hash_password(x.password)
        session.commit()

    return {
        "token": token_for(user.id),
        "user": profile(user)
    }


# ============================================================
# 11. USER PROFILE
# ============================================================

@app.get("/api/profile")
def get_profile(user=Depends(user_dep)):

    return profile(user)


@app.put("/api/profile")
def update_profile(
    x: Signup,
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    validate_diet(x.diet)

    user.diet = x.diet
    user.allergens = json.dumps(x.allergens)
    user.city = x.city
    user.budget = x.budget
    user.address = x.address

    session.commit()

    return profile(user)


# ============================================================
# 12. COMPETITION EVALUATION TOKEN
# ============================================================

@app.post("/api/eval/token")
def eval_token(x: TokenRequest, session: Session = Depends(db)):

    validate_diet(x.diet)

    email = (
        "eval+"
        + hashlib.md5(
            json.dumps(
                x.model_dump(),
                sort_keys=True
            ).encode()
        ).hexdigest()
        + "@twiggy.local"
    )

    user = session.query(User).filter_by(email=email).first()

    if not user:

        user = User(
            id=secrets.token_hex(8),
            email=email,
            password="eval",
            diet=x.diet,
            allergens=json.dumps(x.allergens),
            city=x.city,
            budget=x.budget
        )

        session.add(user)
        session.commit()

    return {
        "token": token_for(user.id)
    }


# ============================================================
# 13. DIET AND ALLERGEN FILTERING
# ============================================================


def allowed(dish, user):

    # Normalize allergen names to avoid singular/plural mismatches.
    def normalize_allergen(name):
        name = str(name).strip().lower()

        aliases = {
            "peanuts": "peanut",
            "groundnut": "peanut",
            "groundnuts": "peanut",
        }

        return aliases.get(name, name)

    user_allergens = {
        normalize_allergen(item)
        for item in json.loads(user.allergens or "[]")
    }

    dish_allergens = {
        normalize_allergen(item)
        for item in dish.get("allergens", [])
    }

    # Never recommend a dish containing a saved allergen.
    if user_allergens.intersection(dish_allergens):
        return False

    veg_type = dish.get("veg_type", "").lower()

    # Vegetarian users.
    if user.diet == "veg" and veg_type != "veg":
        return False

    # Jain users.
    if user.diet == "jain":

        if veg_type != "veg":
            return False

        if not dish.get("jain_friendly", False):
            return False

    # Eggetarian users can eat vegetarian and egg dishes.
    if user.diet == "eggetarian" and veg_type == "nonveg":
        return False

    return True

# ============================================================
# 14. DELIVERY TIME ESTIMATION
# ============================================================

def travel_minutes(restaurant, user):

    centres = {
        "Bengaluru": (12.9716, 77.5946),
        "Mumbai": (19.076, 72.8777),
        "Delhi": (28.6139, 77.209),
        "Hyderabad": (17.385, 78.4867),
        "Chennai": (13.0827, 80.2707),
        "Pune": (18.5204, 73.8567)
    }

    centre = centres.get(
        user.city,
        centres["Bengaluru"]
    )

    lat1, lon1, lat2, lon2 = map(
        math.radians,
        [
            centre[0],
            centre[1],
            restaurant["lat"],
            restaurant["lng"]
        ]
    )

    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        +
        math.cos(lat1)
        * math.cos(lat2)
        * math.sin((lon2 - lon1) / 2) ** 2
    )

    km = 6371 * 2 * math.asin(math.sqrt(h))

    # Estimate based on a nominal average travel speed.
    return max(
        5,
        math.ceil(km / 25 * 60)
    )


# ============================================================
# 15. RESTAURANT SEARCH
# ============================================================

@app.get("/api/restaurants")
def search_restaurants(
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    veg: Optional[bool] = None,
    min_rating: float = 0,
    max_price: int = 4,
    open_only: bool = True,
    user=Depends(user_dep)
):

    selected_city = city or user.city

    output = []

    for restaurant in restaurants.values():

        if restaurant["city"].lower() != selected_city.lower():
            continue

        if cuisine and cuisine.lower() not in restaurant["cuisine"].lower():
            continue

        if restaurant["rating"] < min_rating:
            continue

        if restaurant["price_band"] > max_price:
            continue

        if open_only and not restaurant["is_open"]:
            continue

        menu = [
            dish
            for dish in dishes.values()
            if (
                dish["restaurant_id"] == restaurant["id"]
                and allowed(dish, user)
            )
        ]

        if veg is True:
            menu = [
                dish
                for dish in menu
                if dish["veg_type"] == "veg"
            ]

        if not menu:
            continue

        output.append({
            **restaurant,
            "estimated_eta_minutes": (
                min(dish["prep_minutes"] for dish in menu)
                + travel_minutes(restaurant, user)
            )
        })

    output.sort(
        key=lambda item: (
            -item["rating"],
            item["estimated_eta_minutes"]
        )
    )

    return {
        "restaurants": output
    }


# ============================================================
# 16. RESTAURANT MENU
# ============================================================

@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, user=Depends(user_dep)):

    if restaurant_id not in restaurants:
        raise HTTPException(
            status_code=404,
            detail="Restaurant not found"
        )

    restaurant = restaurants[restaurant_id]

    menu = [
        dish
        for dish in dishes.values()
        if (
            dish["restaurant_id"] == restaurant_id
            and allowed(dish, user)
        )
    ]

    return {
        "restaurant": restaurant,
        "dishes": menu
    }

# ============================================================
# 17. CART MANAGEMENT
# ============================================================

def view_cart(user, session):

    lines = session.query(CartLine).filter_by(
        user_id=user.id
    ).all()

    items = []

    for line in lines:

        dish = dishes.get(line.dish_id)

        # Recheck current dietary and allergen preferences.
        if not dish or not allowed(dish, user):
            continue

        items.append({
            "dish_id": dish["id"],
            "name": dish["name"],
            "price": dish["price"],
            "quantity": line.quantity,
            "subtotal": dish["price"] * line.quantity,
            "restaurant_id": dish["restaurant_id"]
        })

    return {
        "items": items,
        "total": sum(
            item["subtotal"]
            for item in items
        )
    }


@app.post("/api/cart/items")
def add_to_cart(
    x: AddItem,
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    dish = dishes.get(x.dish_id)

    if not dish:
        raise HTTPException(
            status_code=404,
            detail="Dish not found"
        )

    restaurant = restaurant_for(dish)

    if not restaurant["is_open"]:
        raise HTTPException(
            status_code=409,
            detail="Restaurant is closed"
        )

    if not allowed(dish, user):
        raise HTTPException(
            status_code=400,
            detail="Dish conflicts with your diet or allergen profile"
        )

    current = session.query(CartLine).filter_by(
        user_id=user.id
    ).all()

    for line in current:

        existing_dish = dishes.get(line.dish_id)

        if (
            existing_dish
            and existing_dish["restaurant_id"] != dish["restaurant_id"]
        ):
            raise HTTPException(
                status_code=409,
                detail=(
                    "A cart can contain dishes from one restaurant only. "
                    "Clear it first."
                )
            )

    line = session.query(CartLine).filter_by(
        user_id=user.id,
        dish_id=x.dish_id
    ).first()

    if line:

        if line.quantity + x.quantity > 20:
            raise HTTPException(
                status_code=400,
                detail="Maximum quantity per dish is 20"
            )

        line.quantity += x.quantity

    else:

        session.add(
            CartLine(
                user_id=user.id,
                dish_id=x.dish_id,
                quantity=x.quantity
            )
        )

    session.commit()

    return view_cart(user, session)


@app.get("/api/cart")
def cart(
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    return view_cart(user, session)


@app.delete("/api/cart")
def clear_cart(
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    session.query(CartLine).filter_by(
        user_id=user.id
    ).delete()

    session.commit()

    return {
        "cleared": True
    }


# ============================================================
# 18. ORDER PREVIEW
# ============================================================

@app.post("/api/orders/preview")
def preview_order(
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    cart_data = view_cart(user, session)

    if not cart_data["items"]:
        raise HTTPException(
            status_code=400,
            detail="Cart is empty"
        )

    if cart_data["total"] > user.budget:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Cart total ₹{cart_data['total']} "
                f"exceeds your ₹{user.budget} budget"
            )
        )

    if cart_data["total"] > 2000:
        raise HTTPException(
            status_code=400,
            detail="Orders above ₹2,000 need an additional confirmation"
        )

    restaurant_id = cart_data["items"][0]["restaurant_id"]

    restaurant = restaurants[restaurant_id]

    if not restaurant["is_open"]:
        raise HTTPException(
            status_code=409,
            detail="Restaurant is closed"
        )

    confirmation_id = secrets.token_urlsafe(18)

    preview = Preview(
    id=confirmation_id,
    user_id=user.id,
    total=cart_data["total"],
    items=json.dumps(cart_data["items"], sort_keys=True),
    expires_at=datetime.utcnow() + timedelta(minutes=5)
)

    session.add(preview)
    session.commit()

    return {
        "confirmation_id": confirmation_id,
        "expires_in_seconds": 300,
        "items": cart_data["items"],
        "total": cart_data["total"],
        "message": (
            "Review this order. Place it only after "
            "the user explicitly confirms."
        )
    }


# ============================================================
# 19. PLACE ORDER
# ============================================================


@app.post("/api/orders/place")
def place_order(
    confirmation_id: str,
    user=Depends(user_dep),
    session: Session = Depends(db)
):
    preview = session.query(Preview).filter_by(
        id=confirmation_id,
        user_id=user.id
    ).first()

    if not preview or preview.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired confirmation ID"
        )

    cart_data = view_cart(user, session)

    if preview.items is None:
        raise HTTPException(
            status_code=409,
            detail="Preview data unavailable. Please preview again."
        )

    current_items = json.dumps(
        cart_data["items"],
        sort_keys=True
    )

    if (
        cart_data["total"] != preview.total
        or current_items != preview.items
    ):
        raise HTTPException(
            status_code=409,
            detail="Cart changed after preview. Preview again."
        )

    if cart_data["total"] > user.budget:
        raise HTTPException(
            status_code=400,
            detail="Cart exceeds your current budget."
        )

    restaurant_ids = {
        item["restaurant_id"]
        for item in cart_data["items"]
    }

    if len(restaurant_ids) != 1:
        raise HTTPException(
            status_code=400,
            detail="Please order from one restaurant at a time."
        )

    restaurant_id = next(iter(restaurant_ids))
    restaurant = restaurants.get(restaurant_id)

    if not restaurant or not restaurant["is_open"]:
        raise HTTPException(
            status_code=409,
            detail="Restaurant is closed."
        )

    order_id = "TG-" + secrets.token_hex(4).upper()

    order = Order(
        id=order_id,
        user_id=user.id,
        total=cart_data["total"],
        items=json.dumps(cart_data["items"]),
        status="PLACED"
    )

    session.add(order)

    session.query(CartLine).filter_by(
        user_id=user.id
    ).delete()

    session.delete(preview)

    session.commit()

    return {
        "order_id": order_id,
        "status": "PLACED",
        "total": cart_data["total"]
    }

# ============================================================
# 20. ORDER HISTORY
# ============================================================

@app.get("/api/orders")
def list_orders(
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    orders = session.query(Order).filter_by(
        user_id=user.id
    ).all()

    return {
        "orders": [
            {
                "order_id": order.id,
                "status": order.status,
                "total": order.total,
                "items": json.loads(order.items)
            }
            for order in orders
        ]
    }



# ============================================================
# 21. ORDER TRACKING
# ============================================================


@app.get("/api/orders/{order_id}/track")
def track_order(
    order_id: str,
    user=Depends(user_dep),
    session: Session = Depends(db)
):
    order = session.query(Order).filter_by(
        id=order_id,
        user_id=user.id
    ).first()

    if not order:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    # Read-only tracking: never change order status here.
    return {
        "order_id": order.id,
        "status": order.status
    }

# ============================================================
# 22. CANCEL ORDER
# ============================================================

@app.post("/api/orders/{order_id}/cancel")
def cancel_order(
    order_id: str,
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    order = session.query(Order).filter_by(
        id=order_id,
        user_id=user.id
    ).first()

    if not order:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    if order.status not in ("PLACED", "ACCEPTED"):
        raise HTTPException(
            status_code=409,
            detail="This order can no longer be cancelled"
        )

    order.status = "CANCELLED"

    session.commit()

    return {
        "order_id": order.id,
        "status": order.status
    }


# ============================================================
# 23. AI ASSISTANT - SEARCH HELPERS
# ============================================================


def extract_budget(message, user):
    """
    Extract a maximum budget from natural-language requests.
    Supports under 300, below ₹300, max 500,
    up to 1,000 and ₹300 or less.
    """

    text = message.lower().replace(",", "")

    patterns = [
        r"(?:under|below|less than|maximum|max|up to|upto|within)\s*₹?\s*(\d+)",
        r"₹\s*(\d+)\s*(?:or less|maximum|max)"
    ]

    for pattern in patterns:
        match = re.search(pattern, text)

        if match:
            return int(match.group(1))

    return user.budget


def extract_requested_dish(message):
    """
    Find the longest matching dish name or common food keyword.
    """

    text = message.lower()

    dish_names = sorted(
        {
            dish["name"].lower()
            for dish in dishes.values()
        },
        key=len,
        reverse=True
    )

    for name in dish_names:
        if name in text:
            return name

    keywords = [
        "fried rice",
        "gulab jamun",
        "fruit custard",
        "rasmalai",
        "biryani",
        "dosa",
        "idli",
        "pizza",
        "burger",
        "pasta",
        "noodles",
        "sandwich",
        "paneer",
        "chicken",
        "fish",
        "cake"
    ]

    for keyword in keywords:
        if keyword in text:
            return keyword

    return None


def extract_cuisine(message):
    """
    Identify restaurant cuisine preferences.
    """

    text = message.lower()

    cuisine_aliases = {
        "south indian": "south indian",
        "north indian": "north indian",
        "chinese": "chinese",
        "street food": "street food",
        "healthy": "healthy",
        "seafood": "seafood",
        "dessert": "desserts",
        "desserts": "desserts"
    }

    for keyword, cuisine in cuisine_aliases.items():
        if keyword in text:
            return cuisine

    return None


def search_food(message, user):

    """
    Search dishes using:
    - User's city
    - Restaurant availability
    - Dietary preference
    - Allergen restrictions
    - Requested dish
    - Requested cuisine
    - Budget
    """

    requested_dish = extract_requested_dish(message)

    requested_cuisine = extract_cuisine(message)

    budget = extract_budget(message, user)

    candidates = []

    for restaurant in restaurants.values():

        # Restrict results to the user's saved city.
        if restaurant["city"].lower() != user.city.lower():
            continue

        # Do not recommend closed restaurants.
        if not restaurant["is_open"]:
            continue

        # Apply requested restaurant cuisine.
        if requested_cuisine:

            if requested_cuisine not in restaurant["cuisine"].lower():
                continue

        for dish in dishes.values():

            if dish["restaurant_id"] != restaurant["id"]:
                continue

            # Apply saved diet and allergen preferences.
            if not allowed(dish, user):
                continue

            # Search dish names as well as restaurant cuisines.
            if requested_dish:

                if requested_dish not in dish["name"].lower():
                    continue

            # Apply the requested or saved budget.
            if dish["price"] > budget:
                continue

            candidates.append(
                (restaurant, dish)
            )

    # Sort by rating first, then lower price.
    candidates.sort(
        key=lambda item: (
            -item[1]["rating"],
            item[1]["price"],
            -item[0]["rating"]
        )
    )

    return {
        "results": candidates,
        "requested_dish": requested_dish,
        "requested_cuisine": requested_cuisine,
        "budget": budget
    }


# ============================================================
# 24. AI ASSISTANT - CHAT ENDPOINT
# ============================================================

@app.post("/api/agent/chat")
def agent_chat(
    x: ChatRequest,
    user=Depends(user_dep),
    session: Session = Depends(db)
):

    message = x.message.lower().strip()

    # --------------------------------------------------------
    # A. Empty message
    # --------------------------------------------------------

    if not message:

        return {
            "reply": "Tell me what kind of food you are looking for.",
            "tool_calls": []
        }

    # --------------------------------------------------------
    # B. Greetings
    # --------------------------------------------------------

    if (
        message in ("hi", "hello", "hey")
        or message.startswith("hello ")
        or message.startswith("hi ")
        or message.startswith("hey ")
    ):

        return {
            "reply": (
                f"Hi! I can help you find food in {user.city}. "
                f"Your saved diet preference is {user.diet}. "
                "What would you like to eat?"
            ),
            "tool_calls": []
        }

    # --------------------------------------------------------
    # C. Cart requests
    # --------------------------------------------------------

    cart_words = [
        "cart",
        "basket"
    ]

    if any(word in message for word in cart_words):

        cart_data = view_cart(user, session)

        return {
            "reply": (
                f"Your cart has {len(cart_data['items'])} item(s), "
                f"with a total of ₹{cart_data['total']}."
            ),
            "cart": cart_data,
            "tool_calls": [
                {
                    "tool": "view_cart",
                    "status": "success"
                }
            ]
        }

    # --------------------------------------------------------
    # D. Identify food-search requests
    # --------------------------------------------------------

    search_words = [
        "find",
        "search",
        "show",
        "want",
        "order",
        "buy",
        "get me",
        "looking for",
        "recommend",
        "suggest",
        "food",
        "eat",
        "under",
        "below",
        "biryani",
        "dosa",
        "pizza",
        "burger",
        "pasta",
        "noodles",
        "paneer",
        "dessert"
    ]

    is_search_request = any(
        word in message
        for word in search_words
    )

    if not is_search_request:

        return {
            "reply": (
                "I can help you discover restaurants, search dishes, "
                "check your cart and prepare orders. "
                "For example, try: Find vegetarian biryani under ₹300."
            ),
            "tool_calls": []
        }

    # --------------------------------------------------------
    # E. Search the dataset
    # --------------------------------------------------------

    search_result = search_food(message, user)

    candidates = search_result["results"]

    requested_dish = search_result["requested_dish"]

    requested_cuisine = search_result["requested_cuisine"]

    budget = search_result["budget"]

    # --------------------------------------------------------
    # F. No matching results
    # --------------------------------------------------------

    if not candidates:

        description = []

        if requested_dish:
            description.append(requested_dish)

        if requested_cuisine:
            description.append(requested_cuisine)

        if budget is not None:
            description.append(f"within ₹{budget}")

        search_description = " ".join(description)

        return {
            "reply": (
                f"I couldn't find a matching option for "
                f"{search_description or 'your request'} "
                f"in {user.city}. "
                "I checked your saved dietary and allergen preferences. "
                "Would you like to try another dish or budget?"
            ),
            "tool_calls": [
                {
                    "tool": "search_restaurants",
                    "status": "success"
                }
            ]
        }

    # --------------------------------------------------------
    # G. Prepare recommendations
    # --------------------------------------------------------

    recommendations = []

    for restaurant, dish in candidates[:3]:

        recommendations.append({
            "dish_id": dish["id"],
            "name": dish["name"],
            "restaurant": restaurant["name"],
            "restaurant_id": restaurant["id"],
            "price": dish["price"],
            "rating": dish["rating"],
            "restaurant_rating": restaurant["rating"]
        })

    best = recommendations[0]

    # --------------------------------------------------------
    # H. Respond to the user
    # --------------------------------------------------------

    reply = (
        f"I found {best['name']} at {best['restaurant']} "
        f"for ₹{best['price']}. "
        f"It matches your saved {user.diet} dietary preference "
        "and allergen filters. "
        "Would you like me to add it to your cart?"
    )

    if len(recommendations) > 1:

        reply += (
            f" I also found {len(recommendations) - 1} "
            "other matching option(s)."
        )

    return {
        "reply": reply,

        "suggestion": {
            "dish_id": best["dish_id"],
            "name": best["name"],
            "restaurant": best["restaurant"],
            "price": best["price"]
        },

        "recommendations": recommendations,

        "tool_calls": [
            {
                "tool": "search_restaurants",
                "status": "success"
            },
            {
                "tool": "get_menu",
                "status": "success"
            }
        ]
    }
