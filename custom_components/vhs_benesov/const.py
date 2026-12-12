"""Konstanty integrace VHS Benešov."""

DOMAIN = "vhs_benesov"

# Při přidání integrace: stáhnout celou historii z portálu do statistik.
CONF_IMPORT_HISTORY = "import_history"

# Za kolik posledních úplných měsíců se srovnává spotřeba s loňskem. Portál nabízí
# 24 měsíců včetně neúplného, takže 12 (potřeba 24 úplných) nejde.
CONF_COMPARE_MONTHS = "compare_months"
COMPARE_MONTHS_CHOICES = (1, 3, 6)
DEFAULT_COMPARE_MONTHS = 3

# Jednotky zobrazení pro senzory s objemem vody. Senzory mají nativně m³ (stav) a litry
# (den, části dne); zvolená jednotka se nastaví všem hromadně a jde ji změnit i u jednotlivé
# entity v jejím nastavení.
CONF_UNITS = "units"
# Klíče jsou malými písmeny (hassfest vyžaduje [a-z0-9_-] u překladů výběrů).
UNITS_CHOICES = ("l", "m3")
DEFAULT_UNITS = "l"
# Jednotka, kterou už integrace entitám nastavila; brání přepisování ručních změn při restartu.
DATA_UNITS_APPLIED = "units_applied"

# Jednotka odečtů (políčko Nový odečet, senzory Stav vodoměru a stav v kole): litry, nebo m³
# jako na číselníku (kubíky a ručičky za desetinnou čárkou). Spotřeba a ztráty zůstávají
# podle CONF_UNITS. Hodnota akce record_reading je vždy v litrech.
CONF_READING_UNITS = "reading_units"
DEFAULT_READING_UNITS = "l"
# Jednotka, kterou už integrace senzorům stavu nastavila (jako DATA_UNITS_APPLIED).
DATA_READING_UNITS_APPLIED = "reading_units_applied"
# Odečet vyšší o víc než tolik m³ proti sousednímu odečtu je skoro jistě chyba
# (chybějící desetinná čárka, nula navíc).
MAX_READING_JUMP_M3 = 100

# Podružné vodoměry (podúrovně nastavení): vodoměry v domě za hlavním vodoměrem VHS.
SUBENTRY_SUBMETER = "submeter"
CONF_PARENT = "parent"
CONF_SOURCE = "source"
CONF_SOURCE_ENTITY = "source_entity"
CONF_OFFSET_L = "offset_l"
# Sériové (výrobní) číslo podružného vodoměru, nepovinné; ukáže se u zařízení.
CONF_SERIAL = "serial"
# Volitelný první odečet při přidání vodoměru (pole formuláře a uložená hodnota).
CONF_INITIAL_VALUE = "initial_value"
CONF_INITIAL_DATE = "initial_date"
CONF_INITIAL_TIME = "initial_time"
CONF_INITIAL_READING = "initial_reading"
# Odkud podružný vodoměr bere stav: zadání (ručně nebo přes API), nebo jiná entita (např. ESP).
SOURCE_MANUAL = "manual"
SOURCE_ENTITY = "entity"
SOURCE_CHOICES = (SOURCE_MANUAL, SOURCE_ENTITY)
# Stav hlavního vodoměru převzatý z portálu tlačítkem Nahrát data z portálu (mezi odečty).
SOURCE_PORTAL = "portal"
# Klíč hlavního vodoměru mezi odečty a jako nadřazený vodoměr.
MAIN_METER = "main"

# Odkud bere hlavní vodoměr stav pro fakturační období (spotřebu za období a Kč): z portálu
# automaticky, nebo jen z ručních odečtů a dat převzatých tlačítkem Nahrát data z portálu.
# Ztráty se v obou případech počítají k času posledního kola odečtů podružných.
CONF_MAIN_SOURCE = "main_source"
MAIN_SOURCE_PORTAL = "portal"
MAIN_SOURCE_MANUAL = "manual"
MAIN_SOURCE_CHOICES = (MAIN_SOURCE_PORTAL, MAIN_SOURCE_MANUAL)
DEFAULT_MAIN_SOURCE = MAIN_SOURCE_PORTAL

# Fakturační období: datum posledního fakturovaného odečtu (ISO datum), délka období
# v měsících a cena vody (vodné + stočné, Kč za m³). Bez data se senzory období nevytvoří.
CONF_BILLING_START = "billing_start"
CONF_BILLING_MONTHS = "billing_months"
BILLING_MONTHS_CHOICES = (1, 3, 6, 12)
DEFAULT_BILLING_MONTHS = 12
CONF_PRICE = "price"
