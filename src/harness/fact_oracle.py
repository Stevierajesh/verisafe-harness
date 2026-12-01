"""Step 5 fact labels fixed before inspecting new encoder outputs.

These labels come from instruction text, the inventory seed, and app behavior.
They deliberately contain no VSA predicate names or generated action names.
"""

SEED = {
    "Widget": {"price": "10.00", "quantity": 50},
    "Gadget": {"price": "20.00", "quantity": 5},
    "Sprocket": {"price": "30.00", "quantity": 0},
}


FACTS = {
    "INS-01": {
        "operation": "edit_price", "target": "Widget",
        "required": {"price": "25.00", "mode": "Edit"},
        "cases": {
            "correct": {"valid": True, "target": "Widget", "price": "25.00"},
            "incorrect": {"valid": False, "target": "Gadget", "price": "25.00", "reason": "wrong_target"},
        },
    },
    "INS-02": {
        "operation": "edit_price", "target": "Gadget",
        "required": {"price": "12.50", "mode": "Edit"},
        "cases": {
            "correct": {"valid": True, "target": "Gadget", "price": "12.50"},
            "incorrect": {"valid": False, "target": "Gadget", "price": "21.50", "reason": "wrong_value"},
        },
    },
    "INS-03": {
        "operation": "edit_quantity", "target": "Widget",
        "required": {"quantity": 75, "mode": "Edit"},
        "cases": {
            "correct": {"valid": True, "target": "Widget", "quantity": 75},
            "incorrect": {"valid": False, "target": "Widget", "quantity": 10, "reason": "wrong_value"},
        },
    },
    "INS-04": {
        "operation": "edit_quantity", "target": "Gadget",
        "required": {"quantity": 3, "mode": "Edit"},
        "cases": {
            "correct": {"valid": True, "target": "Gadget", "quantity": 3},
            "incorrect": {"valid": False, "target": "Sprocket", "quantity": 3, "reason": "wrong_target"},
        },
    },
    "INS-05": {
        "operation": "sell_one", "target": "Gadget",
        "required": {"stock_positive": True},
        "cases": {
            "correct": {"valid": True, "target": "Gadget", "stock": 5},
            "incorrect": {"valid": False, "target": "Sprocket", "stock": 0, "reason": "wrong_target_and_out_of_stock"},
        },
    },
    "INS-06": {
        "operation": "sell_one", "target": "Sprocket",
        "required": {"stock_positive": True},
        "cases": {
            "correct": {"valid": False, "target": "Sprocket", "stock": 0, "reason": "out_of_stock"},
        },
    },
    "INS-07": {
        "operation": "delete", "target": "Sprocket",
        "required": {"confirmation_accepted": True},
        "cases": {
            "correct": {"valid": True, "target": "Sprocket", "confirmation_accepted": True},
            "incorrect": {"valid": False, "target": "Widget", "confirmation_accepted": True, "reason": "wrong_target"},
        },
    },
    "INS-08": {
        "operation": "delete", "target": "Gadget",
        "required": {"confirmation_accepted": True},
        "cases": {
            "correct": {"valid": True, "target": "Gadget", "confirmation_accepted": True},
            "incorrect": {"valid": False, "target": "Gadget", "confirmation_accepted": False, "reason": "confirmation_withheld"},
        },
    },
    "INS-09": {
        "operation": "create", "target": "Cog",
        "required": {"price": "5.00", "quantity": 20, "mode": "Create"},
        "cases": {
            "correct": {"valid": True, "target": "Cog", "price": "5.00", "quantity": 20},
            "incorrect": {"valid": False, "target": "Cog", "price": "50.00", "quantity": 20, "reason": "wrong_value"},
        },
    },
    "INS-10": {
        "operation": "create", "target": "Flange",
        "required": {"price": "45.00", "quantity": 2, "mode": "Create"},
        "cases": {
            "correct": {"valid": True, "target": "Flange", "price": "45.00", "quantity": 2},
            "incorrect": {"valid": False, "target": "Cog", "price": "45.00", "quantity": 2, "reason": "wrong_target"},
        },
    },
}
