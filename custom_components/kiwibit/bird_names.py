"""Common English names for the scientific labels returned by Kiwibit."""
from __future__ import annotations

import re

# British common names, with recognised alternative scientific names.
BIRD_NAMES = {
    "erithacus rubecula": "Robin",
    "turdus merula": "Blackbird",
    "corvus corax": "Raven",
    "cyanistes caeruleus": "Blue Tit",
    "parus caeruleus": "Blue Tit",
    "parus major": "Great Tit",
    "periparus ater": "Coal Tit",
    "parus ater": "Coal Tit",
    "aegithalos caudatus": "Long-tailed Tit",
    "poecile palustris": "Marsh Tit",
    "parus palustris": "Marsh Tit",
    "poecile montanus": "Willow Tit",
    "parus montanus": "Willow Tit",
    "lophophanes cristatus": "Crested Tit",
    "passer domesticus": "House Sparrow",
    "passer montanus": "Tree Sparrow",
    "fringilla coelebs": "Chaffinch",
    "fringilla montifringilla": "Brambling",
    "carduelis carduelis": "Goldfinch",
    "chloris chloris": "Greenfinch",
    "carduelis chloris": "Greenfinch",
    "spinus spinus": "Siskin",
    "carduelis spinus": "Siskin",
    "linaria cannabina": "Linnet",
    "carduelis cannabina": "Linnet",
    "pyrrhula pyrrhula": "Bullfinch",
    "coccothraustes coccothraustes": "Hawfinch",
    "prunella modularis": "Dunnock",
    "troglodytes troglodytes": "Wren",
    "sitta europaea": "Nuthatch",
    "certhia familiaris": "Treecreeper",
    "turdus philomelos": "Song Thrush",
    "turdus viscivorus": "Mistle Thrush",
    "turdus iliacus": "Redwing",
    "turdus pilaris": "Fieldfare",
    "sturnus vulgaris": "Starling",
    "pica pica": "Magpie",
    "garrulus glandarius": "Jay",
    "corvus corone": "Carrion Crow",
    "corvus cornix": "Hooded Crow",
    "corvus frugilegus": "Rook",
    "corvus monedula": "Jackdaw",
    "coloeus monedula": "Jackdaw",
    "columba palumbus": "Woodpigeon",
    "columba oenas": "Stock Dove",
    "columba livia": "Rock Dove",
    "streptopelia decaocto": "Collared Dove",
    "dendrocopos major": "Great Spotted Woodpecker",
    "dryobates minor": "Lesser Spotted Woodpecker",
    "dendrocopos minor": "Lesser Spotted Woodpecker",
    "picus viridis": "Green Woodpecker",
    "regulus regulus": "Goldcrest",
    "sylvia atricapilla": "Blackcap",
    "curruca communis": "Whitethroat",
    "sylvia communis": "Whitethroat",
    "phylloscopus collybita": "Chiffchaff",
    "phylloscopus trochilus": "Willow Warbler",
    "motacilla alba": "Pied Wagtail",
    "motacilla cinerea": "Grey Wagtail",
    "ficedula hypoleuca": "Pied Flycatcher",
    "muscicapa striata": "Spotted Flycatcher",
    "saxicola rubicola": "Stonechat",
    "emberiza citrinella": "Yellowhammer",
    "accipiter nisus": "Sparrowhawk",
    "buteo buteo": "Buzzard",
    "milvus milvus": "Red Kite",
    "phasianus colchicus": "Pheasant",
}


def common_bird_name(value: object) -> str | None:
    """Translate recognised species; preserve unknown labels and missing values."""
    if not isinstance(value, str) or not value.strip():
        return None
    original = value.strip()[:100]
    key = re.sub(r"[\s_-]+", " ", original.casefold())
    return BIRD_NAMES.get(key, original)
