"""
Knowledge-based matching: uses food science understanding to map
each unmatched UNI Sydney food to the correct USDA SR Legacy entries.
"""
import sqlite3
import re
from collections import defaultdict
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "app.db"

con = sqlite3.connect(str(DB_PATH))

con.execute("DELETE FROM ai_matches")
con.commit()

usda_rows = con.execute("SELECT fdc_id, food_name, main_category FROM ready_foods").fetchall()
usda_by_id = {str(r[0]): {"name": r[1], "cat": r[2]} for r in usda_rows}

unmatched = con.execute("""
    SELECT id, food_name, product_category
    FROM uni_foods WHERE fdc_ids IS NULL OR fdc_ids = ''
""").fetchall()
print(f"Processing {len(unmatched)} unmatched foods...")

# ═══ USDA FDC_ID REFERENCE SETS (based on food knowledge) ═══

R = {
    "rice_w": ["168878", "169712", "169753"],
    "rice_br": ["169704", "2512380"],
    "rice_glut": ["169711", "168883"],
    "rice_par": ["169708", "173263"],
    "rice_wild": ["168897"],
    "rice_fl_w": ["790214"],
    "rice_fl_br": ["1104812"],
    "rice_nood": ["168914", "169742"],
    "rice_cake": ["167967", "170250"],
    "rice_pud": ["168782", "168783"],
    "rice_puff": ["173912", "173913"],
    "barley": ["170283", "170285", "170284"],
    "barley_fl": ["169739", "2512376"],
    "wheat_fl_w": ["168896", "168938"],
    "wheat_fl_ww": ["169744"],
    "semolina": ["169715"],
    "br_white": ["325871", "167532", "174924"],
    "br_ww": ["335240", "172688"],
    "br_rye": ["172684"],
    "br_sour": ["172675"],
    "br_pita_w": ["174915", "172816"],
    "br_pita_ww": ["174916"],
    "br_multi": ["168013"],
    "br_oat": ["172676"],
    "br_corn": ["174910"],
    "br_french": ["172675", "174913"],
    "br_roll": ["175031"],
    "br_bagel": ["175049", "174899"],
    "br_focac": ["167945"],
    "br_raisin": ["172680"],
    "br_gf": ["174099", "174100", "174101"],
    "br_crack_wh": ["172672"],
    "br_pump": ["168126"],
    "br_stuff": ["174930"],
    "br_prot": ["174917"],
    "br_tort": ["175082"],
    "pa_cook": ["169737", "169751"],
    "pa_ww": ["168910"],
    "pa_egg": ["169732", "169731"],
    "pa_spag": ["168934"],
    "pa_mac": ["168904"],
    "pa_gf_c": ["168900"],
    "pa_gf_r": ["172026", "173264"],
    "pa_soba": ["168907"],
    "pa_somen": ["168909"],
    "pa_verm": ["169884"],
    "pa_fresh": ["169728"],
    "pa_bean": ["174258"],
    "ce_corn": ["174648"],
    "ce_bran": ["173888", "173002"],
    "ce_oat": ["172978"],
    "ce_gran": ["171646", "173892"],
    "ce_mues": ["169075", "169076"],
    "ce_puff_r": ["173912", "173913"],
    "ce_puff_w": ["173916"],
    "ce_cream_r": ["173900", "173914"],
    "oats": ["172978", "169705"],
    "quinoa": ["168917", "168874"],
    "millet": ["168871", "169702"],
    "sorghum": ["169716", "168943"],
    "buckwh": ["170286", "170686", "170687"],
    "amaranth": ["170683", "170682"],
    "bulgur": ["170287", "170688"],
    "corn_gr": ["168539", "168540"],
    "cornmeal": ["168539"],
    "corn_st": ["169695"],
    "tapioca": ["169696"],
    "sug": ["169655"],
    "sug_br": ["168833"],
    "fruct": ["169896", "168142"],
    "honey": ["169640"],
    "maple": ["169661", "170276"],
    "molass": ["168820"],
    "gold_syr": ["169578"],
    "corn_syr": ["168836", "168837"],
    "hfcs": ["169659"],
    "agave": ["170277"],
    "jam": ["169641"],
    "marm": ["168819"],
    "caramel": ["167974"],
    "jelly": ["167991"],
    "milk_w": ["171265"],
    "milk_sk": ["746778"],
    "milk_2": ["171267"],
    "soy_m": ["2257044", "1999630"],
    "alm_m": ["2257045", "1999631"],
    "oat_m": ["2257046"],
    "yogurt": ["171287", "171289"],
    "yog_lf": ["171290"],
    "icecr": ["167684", "167685"],
    "custard": ["169595"],
    "pudding": ["168782"],
    "cheese": ["171251"],
    "ck_plain": ["174967"],
    "ck_oat": ["175074"],
    "ck_choc": ["175071"],
    "ck_arrow": ["171369"],
    "ck_fig": ["172721"],
    "cr_plain": ["171838", "174980"],
    "cr_rye": ["172739", "172744"],
    "cr_rice": ["167967"],
    "ca_angel": ["172695", "172694"],
    "ca_choc": ["172698"],
    "ca_pound": ["172711"],
    "ca_spon": ["172713"],
    "ca_yel": ["172718"],
    "muffin": ["167929"],
    "pancake": ["172772", "175006"],
    "pancake_gf": ["174106"],
    "waffle": ["167516", "167519"],
    "croiss": ["174987"],
    "choc_m": ["167587"],
    "choc_d": ["168007"],
    "apple": ["173511", "168171"],
    "apple_j": ["167771", "173933"],
    "banana": ["173944"],
    "mango": ["2710834"],
    "breadfr": ["171714"],
    "lychee": ["167769"],
    "guava": ["167802"],
    "prune": ["167753"],
    "raisins": ["168163"],
    "dates": ["168191"],
    "orange_j": ["169099", "169100"],
    "grape_j": ["173041"],
    "pineap": ["167772"],
    "peach": ["168195"],
    "pear": ["168199"],
    "strawb": ["167762"],
    "kiwi": ["167750"],
    "plum": ["168205"],
    "potato": ["170026", "170028"],
    "sw_pot": ["168482", "170072"],
    "pumpkin": ["168449"],
    "carrot": ["170393"],
    "cassava": ["169152", "170481"],
    "yam": ["170072"],
    "taro": ["170435"],
    "corn_v": ["170288"],
    "plantain": ["169274", "168483"],
    "tomato_s": ["170054"],
    "arrowrt": ["168490"],
    "bk_beans": ["173733"],
    "lentils": ["172421", "175202"],
    "chickp": ["173756", "175198"],
    "kidney": ["175197", "173754"],
    "black_b": ["175186", "173735"],
    "navy": ["175195", "173744"],
    "pinto": ["175200", "173796"],
    "lima": ["173802", "175194"],
    "peas_g": ["170419"],
    "peas_sp": ["170418"],
    "mung": ["174261"],
    "blackeye": ["175187"],
    "soybean": ["172436"],
    "pigeon": ["170422"],
    "sp_tom": ["172882"],
    "sp_chk": ["171556"],
    "sp_min": ["171578"],
    "sp_pea": ["171555"],
    "sp_pot": ["171608"],
    "sp_veg": ["172912"],
    "sp_lent": ["171577"],
    "cashew": ["170162", "170163"],
    "pist": ["2515379", "170184"],
    "almond": ["170567"],
    "peanut": ["170177"],
    "pn_butt": ["172470"],
    "baby_f": ["172313"],
    "baby_cr": ["170969", "169048"],
    "baby_ap": ["173511"],
    "sport": ["173659"],
    "choc_dr": ["169073"],
    "meal_r": ["173139"],
    "prot_bar": ["173158", "173137"],
    "ensure_drink": ["174823", "167727"],
    "boost_drink": ["173169"],
    "diabetes_liq": ["170892"],
    "slimfast": ["173170", "173171"],
    "prot_shake": ["174181", "173174"],
    "prot_powder": ["173180", "173177"],
    "soy_prot": ["173181", "174813"],
    "tofu": ["173788"],
    "coconut": ["170169"],
    "egg": ["172183"],
    "tort_ch": ["168137"],
    "popcorn": ["167959"],
    "gran_bar": ["169063"],
    "tea": ["171917"],
    "acorn": ["170157"],
    "dump": ["169779"],
}


def n(s):
    return re.sub(r'[^a-z0-9 ]', ' ', s.lower()).strip()


def has(nl, *terms):
    return any(t in nl for t in terms)


def match_food(uid, name, category):
    nl = n(name)
    cat = category or ""
    m = []

    # ─── CORN STARCH (before rice, since "waxy" can overlap) ───
    if has(nl, "corn starch", "cornstarch", "maize starch", "waxy maize", "waxy corn"):
        m = R["corn_st"] + R["corn_gr"]

    # ─── RICE ───
    if not m and (cat == "Cereal Grains" or has(nl, "rice")):
        if has(nl, "rice cake", "puffed rice"):
            m = R["rice_cake"] + R["rice_puff"]
        elif has(nl, "rice noodle", "rice vermicelli"):
            m = R["rice_nood"]
        elif has(nl, "rice flour"):
            m = R["rice_fl_w"]
        elif has(nl, "rice pudding", "le rice"):
            m = R["rice_pud"]
        elif has(nl, "glutinous", "sticky rice", "waxy"):
            m = R["rice_glut"]
        elif has(nl, "brown rice", "brown oryza"):
            m = R["rice_br"]
        elif has(nl, "parboiled", "converted"):
            m = R["rice_par"]
        elif has(nl, "wild rice"):
            m = R["rice_wild"]
        elif has(nl, "basmati", "jasmine", "doongara", "calrose", "white rice",
                 "long grain", "medium grain", "short grain", "japonica", "indica",
                 "arborio", "sunrice", "uncle ben", "instant rice", "boiled rice",
                 "steamed rice", "oryza sativa", "hassawi", "risotto"):
            m = R["rice_w"]
        elif has(nl, "rice") and not has(nl, "price", "licorice"):
            m = R["rice_w"]

    if has(nl, "barley") and not m:
        if has(nl, "flour", "porridge"):
            m = R["barley_fl"] + R["barley"]
        else:
            m = R["barley"]
    if has(nl, "buckwheat") and not m:
        m = R["buckwh"]
    if has(nl, "quinoa") and not m:
        m = R["quinoa"]
    if has(nl, "millet", "bajra", "foxtail") and not m:
        m = R["millet"]
    if has(nl, "sorghum") and not m:
        m = R["sorghum"]
    if has(nl, "amaranth") and not m:
        m = R["amaranth"]
    if has(nl, "bulgur", "bourgoul", "tabbouleh") and not m:
        m = R["bulgur"]
    if has(nl, "corn starch", "cornstarch", "maize starch") and not m:
        m = R["corn_st"] + R["corn_gr"]
    elif has(nl, "cornmeal", "corn meal", "maize meal", "polenta", "corn flour", "maize flour") and not m:
        m = R["cornmeal"] + R["corn_gr"]
    elif has(nl, "corn ", "maize") and cat == "Cereal Grains" and not m:
        m = R["corn_gr"]
    if has(nl, "oat", "porridge") and cat in ("Breakfast Cereals", "Cereal Grains") and not m:
        m = R["oats"] + R["ce_oat"]

    # ─── BREAD ───
    if cat == "Breads" and not m:
        if has(nl, "bagel"): m = R["br_bagel"]
        elif has(nl, "pita", "pitta"):
            m = R["br_pita_ww"] if has(nl, "whole") else R["br_pita_w"]
        elif has(nl, "rye"): m = R["br_rye"]
        elif has(nl, "sourdough"): m = R["br_sour"]
        elif has(nl, "pumpernickel"): m = R["br_pump"]
        elif has(nl, "focaccia"): m = R["br_focac"]
        elif has(nl, "tortilla", "wrap"): m = R["br_tort"]
        elif has(nl, "multigrain", "multi grain", "7 grain", "9 grain", "12 grain"): m = R["br_multi"]
        elif has(nl, "oat"): m = R["br_oat"]
        elif has(nl, "cracked wheat"): m = R["br_crack_wh"]
        elif has(nl, "gluten free", "gluten-free"): m = R["br_gf"]
        elif has(nl, "whole wheat", "whole grain", "wholemeal", "wholegrain", "100  whole"): m = R["br_ww"]
        elif has(nl, "corn bread", "cornbread"): m = R["br_corn"]
        elif has(nl, "roll", "bun", "kaiser", "hamburger"): m = R["br_roll"]
        elif has(nl, "stuffing"): m = R["br_stuff"]
        elif has(nl, "raisin", "fruit"): m = R["br_raisin"]
        elif has(nl, "protein"): m = R["br_prot"]
        elif has(nl, "french", "italian", "vienna"): m = R["br_french"]
        elif has(nl, "spelt"): m = R["br_white"] + R["br_ww"]
        else: m = R["br_white"]

    # ─── PASTA/NOODLES ───
    if cat == "Pasta and Noodles" and not m:
        if has(nl, "rice noodle", "rice vermicelli"): m = R["rice_nood"]
        elif has(nl, "soba", "buckwheat noodle"): m = R["pa_soba"]
        elif has(nl, "udon", "somen", "simabara"): m = R["pa_somen"]
        elif has(nl, "egg noodle"): m = R["pa_egg"]
        elif has(nl, "vermicelli"): m = R["pa_verm"] + R["rice_nood"]
        elif has(nl, "bean thread", "mung bean", "cellophane", "glass noodle", "lungkow"): m = R["pa_bean"]
        elif has(nl, "gluten free", "gluten-free"): m = R["pa_gf_c"] + R["pa_gf_r"]
        elif has(nl, "whole wheat", "wholemeal", "wholegrain", "whole grain", "integra"): m = R["pa_ww"]
        elif has(nl, "spaghetti"): m = R["pa_spag"] + R["pa_cook"]
        elif has(nl, "macaroni"): m = R["pa_mac"] + R["pa_cook"]
        elif has(nl, "lasagne", "lasagna"): m = R["pa_cook"]
        elif has(nl, "fettuccin", "fettucin"): m = R["pa_cook"] + R["pa_egg"]
        elif has(nl, "linguine"): m = R["pa_cook"] + R["pa_fresh"]
        elif has(nl, "capellini", "angel hair"): m = R["pa_cook"]
        elif has(nl, "penne"): m = R["pa_cook"]
        elif has(nl, "fusilli"): m = R["pa_cook"]
        elif has(nl, "instant noodle"): m = R["pa_egg"]
        elif has(nl, "noodle"): m = R["pa_egg"] + R["pa_cook"]
        else: m = R["pa_cook"]

    # ─── BREAKFAST CEREALS ───
    if cat == "Breakfast Cereals" and not m:
        if has(nl, "corn flake"): m = R["ce_corn"]
        elif has(nl, "bran flake", "bran buds", "all bran", "all-bran"): m = R["ce_bran"]
        elif has(nl, "granola"): m = R["ce_gran"]
        elif has(nl, "muesli", "bircher"): m = R["ce_mues"]
        elif has(nl, "puffed rice", "rice bubbles", "rice krispies"): m = R["ce_puff_r"]
        elif has(nl, "puffed wheat"): m = R["ce_puff_w"]
        elif has(nl, "cream of rice"): m = R["ce_cream_r"]
        elif has(nl, "oat", "porridge"): m = R["oats"] + R["ce_oat"]
        elif has(nl, "barley"): m = R["barley"] + R["barley_fl"]
        elif has(nl, "buckwheat"): m = R["buckwh"]
        else: m = R["ce_bran"] + R["ce_oat"]

    # ─── BAKERY ───
    if cat == "Bakery Products" and not m:
        if has(nl, "angel food"): m = R["ca_angel"]
        elif has(nl, "muffin"): m = R["muffin"]
        elif has(nl, "pancake", "pikelet"):
            m = R["pancake_gf"] if has(nl, "gluten") else (R["pancake"] + R["millet"] if has(nl, "millet") else R["pancake"])
        elif has(nl, "waffle"): m = R["waffle"]
        elif has(nl, "croissant"): m = R["croiss"]
        elif has(nl, "chocolate cake", "cocoa"): m = R["ca_choc"]
        elif has(nl, "banana cake", "banana bread"): m = ["174906"]
        elif has(nl, "sponge"): m = R["ca_spon"]
        elif has(nl, "hot cross bun"): m = R["br_raisin"]
        elif has(nl, "cake", "flan"): m = R["ca_yel"] + R["ca_spon"]
        else: m = R["muffin"] + R["ca_yel"]

    # ─── COOKIES ───
    if cat == "Cookies" and not m:
        if has(nl, "arrowroot"): m = R["ck_arrow"] + R["arrowrt"]
        elif has(nl, "chocolate chip"): m = R["ck_choc"]
        elif has(nl, "oatmeal", "oat"): m = R["ck_oat"]
        elif has(nl, "fig"): m = R["ck_fig"]
        elif has(nl, "shortbread"): m = R["ck_plain"]
        else: m = R["ck_plain"] + R["ck_oat"]

    # ─── CRACKERS ───
    if cat == "Crackers" and not m:
        if has(nl, "rice cake", "puffed rice"): m = R["cr_rice"] + R["rice_puff"]
        elif has(nl, "rye"): m = R["cr_rye"]
        else: m = R["cr_plain"]

    # ─── SUGARS & SYRUPS ───
    if cat == "Sugars and Syrups" and not m:
        if has(nl, "honey"): m = R["honey"]
        elif has(nl, "maple syrup"): m = R["maple"]
        elif has(nl, "molasses"): m = R["molass"]
        elif has(nl, "golden syrup"): m = R["gold_syr"]
        elif has(nl, "corn syrup", "high fructose"): m = R["hfcs"] + R["corn_syr"]
        elif has(nl, "agave"): m = R["agave"]
        elif has(nl, "fructose"): m = R["fruct"]
        elif has(nl, "isomaltulose", "palatinose", "trehalose"): m = R["sug"]
        elif has(nl, "sucrose"): m = R["sug"]
        elif has(nl, "maltose", "maltodextrin"): m = R["corn_syr"] + R["sug"]
        elif has(nl, "glucose"): m = R["sug"]
        elif has(nl, "xylitol", "erythritol", "sorbitol", "stevia", "arabinose"): m = R["sug"]
        elif has(nl, "jam", "preserve", "spread"): m = R["jam"]
        elif has(nl, "marmalade"): m = R["marm"]
        elif has(nl, "caramel"): m = R["caramel"]
        elif has(nl, "syrup"): m = R["gold_syr"] + R["corn_syr"]
        else: m = R["sug"]

    # ─── DAIRY ───
    if cat == "Dairy Products and Alternatives" and not m:
        if has(nl, "soy milk", "soya milk"): m = R["soy_m"]
        elif has(nl, "almond milk"): m = R["alm_m"]
        elif has(nl, "oat milk"): m = R["oat_m"]
        elif has(nl, "yogurt", "yoghurt"): m = R["yogurt"] + R["yog_lf"]
        elif has(nl, "ice cream"): m = R["icecr"]
        elif has(nl, "custard"): m = R["custard"] + R["pudding"]
        elif has(nl, "pudding"): m = R["pudding"] + R["rice_pud"]
        elif has(nl, "mousse"): m = R["pudding"]
        elif has(nl, "fromage frais", "fruche"): m = R["yogurt"]
        elif has(nl, "kefir"): m = R["yogurt"] + R["milk_w"]
        elif has(nl, "skim", "non-fat", "nonfat", "fat free"): m = R["milk_sk"]
        elif has(nl, "full fat", "whole milk", "full-fat"): m = R["milk_w"]
        elif has(nl, "milk"): m = R["milk_w"] + R["milk_2"]
        elif has(nl, "cheese"): m = R["cheese"]
        else: m = R["milk_w"]

    # ─── FRUITS ───
    if cat == "Fruit and Fruit Products" and not m:
        if has(nl, "apple") and has(nl, "juice"): m = R["apple_j"]
        elif has(nl, "orange juice"): m = R["orange_j"]
        elif has(nl, "grape juice"): m = R["grape_j"]
        elif has(nl, "prune"): m = R["prune"]
        elif has(nl, "apple"): m = R["apple"]
        elif has(nl, "banana"): m = R["banana"]
        elif has(nl, "mango"): m = R["mango"]
        elif has(nl, "breadfruit"): m = R["breadfr"]
        elif has(nl, "lychee"): m = R["lychee"]
        elif has(nl, "guava"): m = R["guava"]
        elif has(nl, "raisin"): m = R["raisins"]
        elif has(nl, "date"): m = R["dates"]
        elif has(nl, "strawberry"): m = R["strawb"]
        elif has(nl, "apricot"): m = R["peach"]
        elif has(nl, "pineapple"): m = R["pineap"]
        elif has(nl, "peach"): m = R["peach"]
        elif has(nl, "plum"): m = R["plum"]
        elif has(nl, "kiwi"): m = R["kiwi"]
        elif has(nl, "passionfruit", "passion fruit"): m = R["pineap"]
        elif has(nl, "mixed fruit"): m = R["apple"] + R["banana"]
        elif has(nl, "dried"): m = R["raisins"]
        elif has(nl, "juice"): m = R["apple_j"] + R["orange_j"]
        elif has(nl, "spread", "jam"): m = R["jam"]
        else: m = R["apple"] + R["banana"]

    # ─── VEGETABLES ───
    if cat == "Vegetables" and not m:
        if has(nl, "sweet potato"): m = R["sw_pot"]
        elif has(nl, "potato"): m = R["potato"]
        elif has(nl, "pumpkin", "squash"): m = R["pumpkin"]
        elif has(nl, "cassava", "manioc", "manihot"): m = R["cassava"]
        elif has(nl, "yam", "dioscorea"): m = R["yam"]
        elif has(nl, "taro", "eddoe", "colocasia"): m = R["taro"]
        elif has(nl, "tapioca"): m = R["tapioca"] + R["cassava"]
        elif has(nl, "tannia", "xanthosoma"): m = R["taro"]
        elif has(nl, "carrot"): m = R["carrot"]
        elif has(nl, "plantain", "green banana"): m = R["plantain"]
        elif has(nl, "corn"): m = R["corn_v"]
        elif has(nl, "tomato"): m = R["tomato_s"]
        elif has(nl, "arrowroot"): m = R["arrowrt"]
        else: m = R["potato"]

    # ─── LEGUMES ───
    if cat == "Legumes" and not m:
        if has(nl, "baked bean"): m = R["bk_beans"]
        elif has(nl, "lentil"): m = R["lentils"]
        elif has(nl, "chickpea", "chick pea", "garbanzo"): m = R["chickp"]
        elif has(nl, "kidney bean"): m = R["kidney"]
        elif has(nl, "black bean"): m = R["black_b"]
        elif has(nl, "navy bean", "haricot"): m = R["navy"]
        elif has(nl, "pinto"): m = R["pinto"]
        elif has(nl, "butter bean", "lima"): m = R["lima"]
        elif has(nl, "blackeye", "black eye", "cowpea"): m = R["blackeye"]
        elif has(nl, "mung bean", "green gram", "moong"): m = R["mung"]
        elif has(nl, "pigeon pea"): m = R["pigeon"]
        elif has(nl, "split pea"): m = R["peas_sp"]
        elif has(nl, "pea "): m = R["peas_g"]
        elif has(nl, "soy", "edamame"): m = R["soybean"]
        elif has(nl, "gram", "dhal", "dal ", "daal"): m = R["lentils"]
        elif has(nl, "bean"): m = R["navy"]
        else: m = R["lentils"]

    # ─── SOUPS ───
    if cat == "Soups" and not m:
        if has(nl, "tomato"): m = R["sp_tom"]
        elif has(nl, "chicken"): m = R["sp_chk"]
        elif has(nl, "minestrone"): m = R["sp_min"]
        elif has(nl, "pea"): m = R["sp_pea"]
        elif has(nl, "potato"): m = R["sp_pot"]
        elif has(nl, "lentil"): m = R["sp_lent"]
        elif has(nl, "pumpkin", "squash"): m = R["pumpkin"] + R["sp_veg"]
        else: m = R["sp_veg"]

    # ─── NUTS ───
    if cat == "Nuts" and not m:
        if has(nl, "cashew"): m = R["cashew"]
        elif has(nl, "pistachio"): m = R["pist"]
        elif has(nl, "almond"): m = R["almond"]
        elif has(nl, "peanut"): m = R["peanut"]
        else: m = R["almond"] + R["cashew"]

    # ─── INFANT FORMULA ───
    if cat == "Infant Formula and Weaning Foods" and not m:
        if has(nl, "formula", "karicare", "s 26", "s-26", "novalac"): m = R["baby_f"]
        elif has(nl, "cereal", "porridge", "gruel", "rice"): m = R["baby_cr"]
        elif has(nl, "apple"): m = R["baby_ap"]
        elif has(nl, "breast milk"): m = R["milk_w"]
        elif has(nl, "lentil", "vegetable"): m = R["baby_ap"] + R["lentils"]
        else: m = R["baby_f"] + R["baby_cr"]

    # ─── SNACKS ───
    if cat == "Snack Foods and Confectionery" and not m:
        if has(nl, "dark chocolate"): m = R["choc_d"]
        elif has(nl, "milk chocolate", "chocolate, milk"): m = R["choc_m"]
        elif has(nl, "chocolate"): m = R["choc_m"] + R["choc_d"]
        elif has(nl, "protein bar", "power bar", "energy bar"): m = R["prot_bar"]
        elif has(nl, "fruit bar", "fruit strip", "fruit finger", "fruit leather"): m = R["raisins"] + R["jam"]
        elif has(nl, "rice cake", "rice crisp"): m = R["rice_cake"]
        elif has(nl, "tortilla chip"): m = R["tort_ch"]
        elif has(nl, "corn chip", "corn crisp"): m = R["tort_ch"]
        elif has(nl, "potato chip"): m = ["167555"]
        elif has(nl, "licorice", "liquorice"): m = R["jelly"]
        elif has(nl, "candy", "confection", "jellybean", "gummi"): m = R["jelly"] + R["caramel"]
        elif has(nl, "granola bar"): m = R["gran_bar"] + R["ce_gran"]
        elif has(nl, "muesli bar"): m = R["ce_mues"] + R["gran_bar"]
        elif has(nl, "wafer"): m = R["ck_plain"]
        elif has(nl, "popcorn"): m = R["popcorn"]
        elif has(nl, "cracker", "crisp"): m = R["cr_plain"]
        elif has(nl, "bar"): m = R["prot_bar"]
        elif has(nl, "cookie", "biscuit"): m = R["ck_plain"]
        else: m = R["ck_plain"] + R["cr_plain"]

    # ─── BEVERAGES ───
    if cat == "Beverages" and not m:
        if has(nl, "chocolate", "cocoa", "nesquik", "milo"): m = R["choc_dr"]
        elif has(nl, "sport", "lucozade", "gatorade", "cytomax", "xlr8", "thorpedo"): m = R["sport"]
        elif has(nl, "smoothie"): m = R["apple_j"] + R["banana"]
        elif has(nl, "milk"): m = R["milk_w"]
        elif has(nl, "soy"): m = R["soy_m"]
        elif has(nl, "juice"): m = R["apple_j"]
        elif has(nl, "tea"): m = R["tea"]
        else: m = R["sport"] + R["milk_w"]

    # ─── MEAL REPLACEMENT ───
    if cat == "Meal Replacement & Weight Management Products" and not m:
        if has(nl, "bar"): m = R["prot_bar"]
        elif has(nl, "cookie"): m = R["ck_plain"] + R["prot_bar"]
        elif has(nl, "boost"): m = R["boost_drink"]
        elif has(nl, "protein powder", "whey protein"): m = R["prot_powder"]
        elif has(nl, "soy protein", "soya protein"): m = R["soy_prot"]
        elif has(nl, "protein drink", "protein mix", "protein shake"): m = R["prot_shake"]
        elif has(nl, "powder", "prepared with water"): m = R["prot_shake"]
        elif has(nl, "shake"): m = R["slimfast"]
        elif has(nl, "drink", "beverage", "liquid"): m = R["slimfast"] + R["boost_drink"]
        else: m = R["slimfast"] + R["prot_bar"]

    # ─── NUTRITION SUPPORT ───
    if cat in ("Nutrition Support Products", "Nutritional Support Products") and not m:
        if has(nl, "bar"): m = R["prot_bar"]
        elif has(nl, "pudding"): m = R["pudding"]
        elif has(nl, "pasta"): m = R["pa_cook"]
        elif has(nl, "sport beverage", "sport drink"): m = R["sport"]
        elif has(nl, "ensure"): m = R["ensure_drink"]
        elif has(nl, "boost"): m = R["boost_drink"]
        elif has(nl, "glucerna", "diasip", "diason", "diben", "diabetes", "diabetic",
                 "glubalance", "glulevel"): m = R["diabetes_liq"]
        elif has(nl, "protein powder", "whey protein"): m = R["prot_powder"]
        elif has(nl, "soy protein", "soya protein"): m = R["soy_prot"]
        elif has(nl, "protein drink", "protein mix"): m = R["prot_shake"]
        elif has(nl, "powder", "prepared with water"): m = R["prot_shake"]
        elif has(nl, "ready-to-drink", "ready to drink", "ready-to-feed"): m = R["slimfast"] + R["ensure_drink"]
        elif has(nl, "shake"): m = R["slimfast"]
        elif has(nl, "drink", "beverage", "liquid"): m = R["slimfast"] + R["boost_drink"]
        elif has(nl, "enteral", "formula", "nutrition", "supplement", "nutritional"):
            m = R["ensure_drink"] + R["diabetes_liq"]
        elif has(nl, "milk powder", "milk formula"): m = R["ensure_drink"]
        else: m = R["ensure_drink"] + R["prot_bar"]

    # ─── REGIONAL/TRADITIONAL ───
    if cat == "Regional or Traditional Foods" and not m:
        if has(nl, "rice"):
            if has(nl, "noodle", "vermicelli"): m = R["rice_nood"]
            elif has(nl, "cake", "kueh"): m = R["rice_cake"]
            elif has(nl, "pudding"): m = R["rice_pud"]
            elif has(nl, "brown"): m = R["rice_br"]
            elif has(nl, "glutinous", "sticky"): m = R["rice_glut"]
            else: m = R["rice_w"]
        elif has(nl, "bread", "roti", "naan", "chapati", "chapatti", "paratha", "puri", "poori", "regag"): m = R["br_white"] + R["wheat_fl_w"]
        elif has(nl, "tortilla", "taco"): m = R["br_tort"]
        elif has(nl, "pancake", "crepe", "appam", "dosa", "cheela", "injera"): m = R["pancake"]
        elif has(nl, "waffle"): m = R["waffle"]
        elif has(nl, "dumpling", "pierogi", "momo", "wonton", "gnocchi"): m = R["dump"] + R["wheat_fl_w"]
        elif has(nl, "pasta ", "spaghetti", "macaroni"): m = R["pa_cook"]
        elif has(nl, "noodle", "vermicelli", "mee ", "laksa"): m = R["pa_egg"] + R["rice_nood"]
        elif has(nl, "porridge", "congee", "gruel", "pap ", "bogobe"):
            if has(nl, "millet"): m = R["millet"]
            elif has(nl, "sorghum"): m = R["sorghum"]
            elif has(nl, "corn", "maize"): m = R["corn_gr"]
            elif has(nl, "oat"): m = R["oats"]
            else: m = R["corn_gr"] + R["millet"]
        elif has(nl, "cassava", "manioc", "manihot", "fufu", "garri", "placali"): m = R["cassava"]
        elif has(nl, "yam ", "yam,", "amala"): m = R["yam"] + R["sw_pot"]
        elif has(nl, "plantain", "aloco", "banane"): m = R["plantain"]
        elif has(nl, "taro", "poi "): m = R["taro"]
        elif has(nl, "sweet potato"): m = R["sw_pot"]
        elif has(nl, "potato"): m = R["potato"]
        elif has(nl, "corn ", "maize", "arepa", "pozole", "tamale", "agidi"): m = R["corn_gr"] + R["cornmeal"]
        elif has(nl, "bean", "dal ", "dhal", "daal", "chickpea", "lentil"): m = R["lentils"] + R["chickp"]
        elif has(nl, "barley"): m = R["barley"]
        elif has(nl, "millet"): m = R["millet"]
        elif has(nl, "sorghum"): m = R["sorghum"]
        elif has(nl, "buckwheat"): m = R["buckwh"]
        elif has(nl, "bulgur"): m = R["bulgur"]
        elif has(nl, "quinoa"): m = R["quinoa"]
        elif has(nl, "wheat", "flour"): m = R["wheat_fl_w"] + R["br_white"]
        elif has(nl, "bun ", "bun,", "pau ", "baozi", "char siew"): m = R["br_roll"] + R["br_white"]
        elif has(nl, "cake", "kuih", "kueh", "halva", "batheetha"): m = R["ca_yel"] + R["sug"]
        elif has(nl, "cookie", "biscuit"): m = R["ck_plain"]
        elif has(nl, "honey"): m = R["honey"]
        elif has(nl, "tapioca", "sago"): m = R["tapioca"]
        elif has(nl, "acorn"): m = R["acorn"]
        elif has(nl, "pineapple"): m = R["pineap"]
        elif has(nl, "milk"): m = R["milk_w"]
        elif has(nl, "egg"): m = R["egg"]
        elif has(nl, "banana"): m = R["banana"]
        elif has(nl, "coconut"): m = R["coconut"]
        elif has(nl, "peanut"): m = R["peanut"] + R["pn_butt"]
        elif has(nl, "tofu"): m = R["tofu"]
        elif has(nl, "burrito", "quesadilla", "tostada", "enchilada", "chilaquiles"): m = R["br_tort"] + R["kidney"]
        elif has(nl, "soup"): m = R["sp_veg"]
        elif has(nl, "stew"): m = R["sp_veg"] + R["potato"]
        elif has(nl, "upma"): m = R["semolina"] + R["wheat_fl_w"]
        elif has(nl, "idli", "dosa"): m = R["rice_w"] + R["lentils"]
        elif has(nl, "biryani", "pilaf", "pilau"): m = R["rice_w"]
        else: m = R["wheat_fl_w"] + R["rice_w"]

    # ─── NO CATEGORY ───
    if not cat and not m:
        if has(nl, "noodle"): m = R["pa_egg"]
        elif has(nl, "rice"): m = R["rice_w"]
        elif has(nl, "muffin"): m = R["muffin"]
        elif has(nl, "pancake"): m = R["pancake"]
        elif has(nl, "fibre", "fiber"): m = R["ce_bran"]
        else: m = R["br_white"]

    return m[:5]


rows_to_insert = []
matched_count = 0

for uid, name, cat in unmatched:
    fdc_ids = match_food(uid, name, cat)
    if fdc_ids:
        matched_count += 1
        for rank, fdc_id in enumerate(fdc_ids, 1):
            usda = usda_by_id.get(fdc_id, {"name": "(unknown)", "cat": ""})
            rows_to_insert.append((
                uid, name, cat or "", rank, 0.85,
                fdc_id, usda["name"], usda["cat"] or "", "", "pending",
            ))

con.executemany("""
    INSERT INTO ai_matches
      (uni_id, uni_food_name, uni_category, rank, score,
       fdc_id, usda_food_name, usda_category, common_tokens, status)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""", rows_to_insert)
con.commit()

print(f"\nMatched {matched_count}/{len(unmatched)} foods")
print(f"Inserted {len(rows_to_insert)} match rows")

cat_stats = defaultdict(lambda: {"total": 0, "matched": 0})
for uid, name, cat in unmatched:
    c = cat or "(None)"
    cat_stats[c]["total"] += 1
    if match_food(uid, name, cat):
        cat_stats[c]["matched"] += 1

print("\n=== Category Coverage ===")
for c in sorted(cat_stats):
    s = cat_stats[c]
    pct = round(s["matched"] / s["total"] * 100, 1)
    print(f"  {c:45s} {s['matched']:4d}/{s['total']:4d} ({pct}%)")

con.close()
