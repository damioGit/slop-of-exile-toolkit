from soe.items import instill as I


class FakePrices:
    def price(self, name):
        table = {"Liquid Paranoia": 0.1, "Diluted Liquid Greed": 0.01, "Concentrated Liquid Isolation": 1.0}
        return {"divine": table[name]} if name in table else None


def test_item_names_and_cost():
    assert I.item_name("Ire") == "Diluted Liquid Ire"
    assert I.item_name("Despair") == "Liquid Despair"
    assert I.item_name("Fear") == "Concentrated Liquid Fear"
    assert I.item_name("Contempt") == "Potent Liquid Contempt"
    c = I.cost(FakePrices(), ["Paranoia", "Greed", "Isolation"])
    assert c["divine"] == 1.11 and c["unpriced"] == []
    c = I.cost(FakePrices(), ["Paranoia", "Fear", "Fear"])
    assert c["divine"] is None and c["known_divine"] == 0.1 and c["unpriced"] == ["Concentrated Liquid Fear"] * 2


def test_recipes_and_lookup():
    r = I.recipes("0_5")
    assert len(r) > 500 and all(len(x["recipe"]) == 3 for x in r.values())
    one = next(iter(r.values()))
    hits = I.lookup("0_5", one["recipe"])
    assert hits[0]["id"] == one["id"] and hits[0]["exact_order"]
    assert all(sorted(h["recipe"]) == sorted(one["recipe"]) for h in hits)
