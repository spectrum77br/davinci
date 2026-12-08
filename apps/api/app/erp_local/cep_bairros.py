"""Neighborhood of a CEP, from IBGE's address register of the 2022 Census (CNEFE, public data at
ftp.ibge.gov.br): for each CEP, the locality most of its census addresses are in, and its city.
In towns the locality is the neighborhood. Kept only where 90% of the CEP's addresses share it:
761,124 of 931,505 CEPs. Against the neighborhoods the ERP had on 27/11/2026 (from the stores
and Bling) it was the same in 66-70%, nearly the same in 7-11%, and mostly a name the buyer
wrote that IBGE does not have otherwise; against Bling, another official one in 6%.

Used only where the store sends no neighborhood (Amazon through UpSeller: in 5 of 56 buyers of
27/11/2026 it was nowhere in the address), never over one the buyer wrote. Read here, in memory
(about 20 MB); no CEP of a buyer leaves the ERP. Built by docs/cep-bairros (scripts there).

The same table tells the city of a CEP (city) where a store names a district as the city: Mercado
Livre, 08/12/2026, "Monte Verde" for a CEP of Camanducaia/MG, and the reading stopped at "município
sem código oficial".
"""

import bisect
import gzip
import re
import threading
from array import array
from pathlib import Path

PATH = Path(__file__).with_name("cep_bairros.tsv.gz")
CITIES_PATH = Path(__file__).with_name("cep_cidades.tsv.gz")
_LOCK = threading.Lock()
_TABLE, _CITIES = {}, {}


def _load(path):
    ceps, cities, places, names, index = array("I"), array("I"), array("I"), [], {}
    with gzip.open(path, "rt", encoding="utf-8") as source:
        for line in source:
            cep, city, name = line.rstrip("\n").split("\t")
            ceps.append(int(cep))
            cities.append(int(city))
            if name not in index:
                index[name] = len(names)
                names.append(name)
            places.append(index[name])
    return ceps, cities, places, names


def _table(cep, path):
    """(the CEP as a number, the table), or None for a CEP that is not one or without the file."""
    path = Path(path or PATH)
    digits = re.sub(r"\D", "", str(cep or ""))
    if len(digits) != 8 or not path.exists():
        return None
    with _LOCK:
        if path not in _TABLE:
            _TABLE.clear()
            _TABLE[path] = _load(path)
        return int(digits), _TABLE[path]


def lookup(cep, path=None):
    """(neighborhood, IBGE city code) of a CEP, or None when the register has no clear one."""
    found = _table(cep, path)
    if not found:
        return None
    key, (ceps, cities, places, names) = found
    at = bisect.bisect_left(ceps, key)
    if at < len(ceps) and ceps[at] == key:
        return names[places[at]], f"{cities[at]:07d}"
    return None


def _cities(path):
    """The CEPs the neighborhood table left out, each with its city: (CEPs, city codes)."""
    path = Path(path or CITIES_PATH)
    if not path.exists():
        return array("I"), array("I")
    with _LOCK:
        if path not in _CITIES:
            ceps, cities = array("I"), array("I")
            with gzip.open(path, "rt", encoding="utf-8") as source:
                for line in source:
                    cep, town = line.rstrip("\n").split("\t")
                    ceps.append(int(cep))
                    cities.append(int(town))
            _CITIES.clear()
            _CITIES[path] = ceps, cities
        return _CITIES[path]


def city(cep, path=None, cities_path=None):
    """IBGE city code of a CEP, or "" when the register cannot tell. A CEP of the neighborhood
    table answers by itself. One it left out (the CEP of a whole town or district has no single
    neighborhood) is in cep_cidades.tsv.gz, from the same register: the city at least 90% of its
    census addresses are in (170,342 CEPs; 39 more had no such city). A CEP the Census did not see
    takes the city of the CEPs right below and right above it, the two tables together, only when
    both are of the same city: CEPs are handed out in runs, city by city, so between two cities
    nobody guesses.

    Against the city on the invoices of 24/10 to 08/12/2026 (6,090 CEPs): the neighborhood table
    3,019 right and 1 wrong (another state: the caller refuses it); the cities table 2,365 right
    and 2 wrong (two towns of Mato Grosso the Census wrote under the CEP of the next one); the two
    neighbors 508 right and 2 wrong (an invoice with the CEP of another city, and a town founded
    inside another's run, which answers by its own name before coming here); 193 unanswered."""
    digits = re.sub(r"\D", "", str(cep or ""))
    if len(digits) != 8:
        return ""
    key, found = int(digits), _table(cep, path)
    below = above = None
    for ceps, towns in ([found[1][:2]] if found else []) + [_cities(cities_path)]:
        at = bisect.bisect_left(ceps, key)
        if at < len(ceps) and ceps[at] == key:
            return f"{towns[at]:07d}"
        if at and (below is None or ceps[at - 1] > below[0]):
            below = ceps[at - 1], towns[at - 1]
        if at < len(ceps) and (above is None or ceps[at] < above[0]):
            above = ceps[at], towns[at]
    if below and above and below[1] == above[1]:
        return f"{below[1]:07d}"
    return ""
