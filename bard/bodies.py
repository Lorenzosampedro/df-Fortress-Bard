"""What shape a creature is, worked out from its name and its description.

Dwarf Fortress has a thousand hand-written creatures and invents more with
every world, so there is no model per creature. There are 16 standard BODIES
and a set of PARTS that fit on any of them, and this module only decides
which. The Codex draws what it is told and knows no animal by name.

The bodies are DF's own. Its generator builds every forgotten beast, titan
and demon on one of 13 templates (BEAST_HUMANOID, BEAST_QUADRUPED_BULKY,
BEAST_WALRUS ...; see `creatures/rcp.lua` in the game's vanilla_procedural
scripts), and the hand-written creatures add a bird, a fish and a merperson.

To teach it an animal, add the word to a line of `_NOUNS`; to give that
animal something of its own, add it to a line of `_WITH`. A creature nothing
here can place gets body None, and is shown under a shroud: no shape is more
honest than a wrong one. `tests/test_bodies.py` runs every creature in the
game through it.
"""

import re

BODIES = ("blob", "snake", "worm", "insect", "spider", "scorpion", "crab",
          "dinosaur", "person", "ape", "bulky", "slinky", "finned", "bird",
          "fish", "merfolk")

# The word that ends last in a name is what the thing is (a spider monkey is
# a monkey), and of two ending together the longer one wins.
_NOUNS = {
    "blob": """blob, guts, creeping eye, flesh ball, sponge, cave floater,
        hungry head, manera, gorlak, octopus, cuttlefish, squid, jellyfish,
        mussel, oyster, nautilus, ammonite, wiwaxia, amoeba, anemone, wagon,
        purring maggot, pond grabber, floating guts, fluffy wambler, grimeling, tullimonstrum""",
    "snake": """snake, serpent, viper, rattlesnake, cobra, python, anaconda,
        adder, mamba, bushmaster, titanoboa, boa, hydra, eel, lamprey,
        hagfish, wyrm, lindworm, oestocephalus, cave crawler, naga""",
    "worm": """worm, earthworm, bristleworm, nematode, leech, snail, slug,
        caterpillar, maggot, larva, grub, creepy crawler, centipede,
        millipede, hallucigenia, opabinia, anomalocaris, aegirocassis,
        arthropleura, trilobite""",
    "insect": """insect, bug, silverfish, mayfly, dragonfly, damselfly,
        stonefly, earwig, grasshopper, cricket, cockroach, roach, termite,
        louse, thrips, aphid, cicada, wasp, bee, honey bee, bumblebee, hornet,
        ant, beetle, stag beetle, rhinoceros beetle, ladybug, weevil, firefly, scarab, snakefly, lacewing,
        fly, mosquito, gnat, flea, scorpionfly, caddisfly, butterfly, moth,
        mantis, meganeura, locust""",
    "spider": "spider, tarantula, tick, mite, harvestman, mimetaster",
    "scorpion": """scorpion, shrimp, lobster, crayfish, hibbertopterus,
        hibbertopterus scouleri, hibbertopterus peachi, drepanopterus,
        jaekelopterus, ostenocaris""",
    "crab": "crab, horseshoe crab",
    "dinosaur": """theropod, iguanodont, iguanodon, kangaroo, wallaby,
        velociraptor, raptor, mononykus, linhenykus, buitreraptor,
        deinonychus, utahraptor, parasaurolophus, microceratus,
        pachycephalosaurus, colepiocephale, tsintaosaurus, therizinosaurus,
        suzhousaurus, nothronychus, carnotaurus, spinosaurus, aegyptiacus,
        mirabilis, tyrannosaurus, oviraptor, hypsilophodon, torvosaurus,
        dilophosaurus, ceratosaurus, allosaurus, afrovenator, eoraptor,
        procompsognathus, rhino lizard, crundle, jabberer""",
    "person": """humanoid, human, man, woman, person, people, dwarf, elf,
        goblin, kobold, gnome, troll, trolless, ogre, ogress, giant, giantess,
        cyclops, ettin, minotaur, colossus, titan, yeti, sasquatch, fairy,
        pixie, nightwing, troglodyte, imp, satyr, blendec, strangler, antman,
        gremlin, reacher, green devourer, werebeast, vampire, necromancer,
        hag, crone, bogeyman, golem, angel, mummy, zombie, skeleton, freak,
        demigod, warrior, archer, spearman, swordsman, bugbear, boogeyman""",
    "ape": """ape, monkey, macaque, mandrill, chimpanzee, bonobo, gorilla,
        orangutan, siamang, gibbon, bilou, drunian, langur, capuchin,
        aye-aye, tamarin, baboon, lemur, loris, koala, sloth, megatherium""",
    "bulky": """quadruped, bear, panda, wombat, elephant, mammoth, horse,
        donkey, mule, zebra, tapir, rhinoceros, rhino, pig, boar, warthog,
        hippopotamus, hippo, camel, llama, alpaca, giraffe, deer, reindeer,
        elk, moose, antelope, gazelle, impala, sheep, ram, goat, ibex, bison,
        buffalo, yak, muskox, bull, cow, ox, unicorn, entelodon, wolf, dog,
        coyote, fox, jackal, dingo, hyena, lion, leopard, jaguar, tiger,
        cheetah, panther, cougar, lynx, bobcat, ocelot, cat, smilodon,
        thylacine, andrewsarchus, deinotherium, miohippus, paraceratherium,
        platybelodon, megacerops, glyptodon, sauropod, hadrosaurid,
        stegosaurid, ceratopsid, ankylosaurid, triceratops, kosmoceratops,
        ankylosaurus, nodosaurus, stegosaurus, kentrosaurus, amargasaurus,
        europasaurus, brachiosaurus, diplodocus, brontosaurus, lystrosaurus,
        diadectes, capybara, chimera, griffon, griffin, centaur, molemarian,
        sphinx, draltha, rutherer, werewolf, turtle, tortoise, porcupine,
        hedgehog, echidna, armadillo, anteater, aardvark, rabbit, hare, cavy,
        chinchilla, marmot, groundhog, badger, beaver, raccoon, wolverine,
        capybara, hamster, mouse, rat, toad, frog, hopper, moghopper, gopher,
        mole, shrew, squirrel, chipmunk, platypus, opossum""",
    "slinky": """lizard, gecko, skink, iguana, anole, chameleon, gila monster,
        monitor, megalania, newt, salamander, axolotl, olm, alligator,
        crocodile, dragon, dimetrodon, weasel, stoat, mink, otter, mongoose,
        civet, pangolin, coati, skunk, naked mole dog, diplocaulus, eryops,
        anteosaurus, gerrothorax, sharovipteryx, drepanosaurus, tiktaalik,
        basilisk, drake, psephoderma""",
    "finned": """walrus, seal, elephant seal, sea lion, archelon, mosasaurus, plesiosaurus,
        manatee, sea monster""",
    "bird": """bird, pterosaur, quetzalcoatlus, sinopterus, archaeopteryx,
        pterodactylus, jeholopterus, rhamphorhynchus, duck, goose, swan,
        turkey, grouse, chicken, hen, rooster, quail, pheasant, guineafowl,
        peafowl, peacock, gull, loon, grebe, albatross, petrel, penguin,
        pelican, stork, heron, vulture, flamingo, falcon, kestrel, condor,
        osprey, buzzard, eagle, harrier, hawk, kite, crane, dove, pigeon,
        parrot, parakeet, cockatoo, cockatiel, lovebird, lorikeet, kea,
        kakapo, cuckoo, owl, nightjar, swift, hummingbird, kingfisher,
        hornbill, quetzal, toucan, woodpecker, lyrebird, thornbill,
        honeyeater, oriole, fantail, shrike, crow, raven, jay, magpie,
        kinglet, lark, swallow, martin, bluejay, bushtit, warbler, thrush, oxpecker,
        starling, mockingbird, wren, nuthatch, sparrow, tanager, cardinal,
        grackle, blackbird, bunting, finch, titmouse, chickadee, waxwing,
        flycatcher, puffin, kiwi, ostrich, emu, cassowary, moa, dodo,
        kelenken, roc, harpy, phoenix, beak dog, bat, fruit bat, bugbat""",
    "fish": """fish, shark, dogfish, wobbegong, angelshark, skate, ray,
        stingray, coelacanth, sturgeon, milkfish, cod, opah, bluefish,
        sunfish, swordfish, marlin, halibut, barracuda, tuna, gar, carp,
        tigerfish, pike, salmon, clownfish, ratfish, herring, shad, anchovy,
        trout, hake, seahorse, glasseye, puffer, sole, flounder, mackerel,
        lungfish, lionfish, loach, bullhead, knifefish, char, molly, guppy, perch,
        grouper, haikouichthys, megalodon, dunkleosteus, ichthyosaurus,
        helicoprion, narwhal, orca, whale, dolphin, porpoise""",
    "merfolk": "merperson, mermaid, merman, merfolk, merpeople, triton, siren",
}

# What an animal has that its body does not. `part` or `part=value`.
_WITH = {
    "neck=long": """sauropod, giraffe, llama, alpaca, camel, amargasaurus,
        europasaurus, brachiosaurus, diplodocus, brontosaurus, plesiosaurus,
        swan, flamingo, ostrich, emu, stork, heron, crane, cassowary, moa""",
    "trunk=long": "elephant, mammoth, deinotherium, platybelodon",
    "trunk=short": "tapir, anteater, aardvark, elephant seal",
    "tusks=2": """elephant, mammoth, deinotherium, walrus, boar, warthog,
        entelodon, smilodon, troll, hippo""",
    "horns=1": "unicorn, rhinoceros, rhino, narwhal, rhinoceros beetle, rhino lizard",
    "horns=2": """cow, bull, ox, bison, buffalo, yak, muskox, goat, ibex, ram,
        sheep, antelope, gazelle, impala, minotaur, satyr, carnotaurus, imp,
        crundle, megacerops""",
    "horns=3": "ceratopsid, triceratops, kosmoceratops",
    "antlers": "deer, reindeer, elk, moose",
    "ears": """rabbit, hare, donkey, mule, kangaroo, wallaby, fox, bat,
        fruit bat, goblin, elf, kobold, gremlin, jackal, aardvark""",
    "humps=1": "camel",
    "sail": "dimetrodon, spinosaurus, aegyptiacus, mirabilis",
    "plates": "stegosaurid, stegosaurus, kentrosaurus",
    "spines": """porcupine, hedgehog, echidna, ankylosaurid, ankylosaurus,
        nodosaurus, wiwaxia, hallucigenia, bristleworm, gila monster,
        puffer, lionfish""",
    "shell=round": """turtle, tortoise, archelon, armadillo, glyptodon,
        mussel, oyster, psephoderma, horseshoe crab, trilobite""",
    "shell=spiral": "snail, nautilus, ammonite",
    "tentacles": """octopus, cuttlefish, squid, jellyfish, nautilus, ammonite,
        creeping eye, anemone, pond grabber, floating guts, green devourer""",
    "wings=skin": """pterosaur, quetzalcoatlus, sinopterus, pterodactylus,
        jeholopterus, rhamphorhynchus, bat, fruit bat, bugbat, dragon, drake,
        nightwing""",
    "wings=feather": "griffon, griffin, sphinx, angel",
    "wings=insect": """mayfly, dragonfly, damselfly, stonefly, cicada, wasp,
        bee, hornet, firefly, snakefly, lacewing, fly, mosquito, gnat,
        scorpionfly, caddisfly, butterfly, moth, meganeura, fairy, pixie""",
    "mandibles": "stag beetle, ant, antman, larva, centipede, termite",
    "proboscis": "mosquito, weevil, butterfly, moth, gnat, tullimonstrum",
    "sting": "wasp, bee, hornet, stingray, scorpionfly",
    "hood": "cobra",
    "beak": "griffon, griffin, platypus, turtle, tortoise, beak dog",
    "rider": "centaur, molemarian",
    "heads=2": "ettin",
    "heads=3": "chimera",
    "heads=7": "hydra",
    "eyes=1": "cyclops, creeping eye",
    "tail=fan": "peacock, peafowl, turkey, lyrebird, fantail, beaver, shrimp, lobster",
}

_COLOURS = ("midnight blue", "turquoise", "teal", "aqua", "azure", "cerulean",
            "blue", "purple", "violet", "lavender", "mauve", "lilac", "lemon",
            "yellow", "gold", "saffron", "amber", "chocolate", "brown",
            "sepia", "umber", "russet", "chestnut", "cinnamon", "tan", "beige",
            "crimson", "scarlet", "red", "maroon", "vermilion", "burgundy",
            "orange", "pumpkin", "copper", "green", "emerald", "jade",
            "olive", "pink", "rose", "fuchsia", "white", "cream", "ivory",
            "pearl", "pale", "black", "charcoal", "ebony", "raven", "gray",
            "grey", "silver", "slate", "ash")
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "a pair of": 2, "three": 3,
            "four": 4, "five": 5}
_MANY = r"\b(a pair of|an?|one|two|three|four|five) "
_FOLK = re.compile(r"(?:[ -]?(?:wo)?m[ae]n|[ -]people)$")


def _table(rows):
    return {word: key for key, words in rows.items()
            for word in re.split(r",\s+", words.strip())}


_BODY_OF = _table(_NOUNS)
_PARTS_OF = {}
for _part, _words in _WITH.items():
    for _word in re.split(r",\s+", _words.strip()):
        _PARTS_OF.setdefault(_word, []).append(_part)
# Words that only describe ("a small insect", "a feathered reptile"), for a
# creature whose name says nothing.
_KIN = {**_BODY_OF, "reptile": "slinky", "amphibian": "slinky",
        "mammal": "bulky", "herbivore": "bulky", "rodent": "bulky",
        "marsupial": "bulky", "feline": "bulky", "canine": "bulky",
        "primate": "ape", "arachnid": "spider", "crustacean": "crab",
        "mollusc": "blob", "mollusk": "blob", "raptor": "dinosaur"}


def _find(text, table, joined=False):
    """The last thing named in `text`, and of those the longest."""
    best = None
    for found in re.finditer(r"[a-z][a-z\-]*", text):
        end = found.end()
        for start in (m.start() for m in re.finditer(r"\b[a-z]", text[:end])):
            word = text[start:end]
            for form in (word, word[:-1] if word.endswith("s") else word):
                if form in table and (best is None or end > best[0]):
                    best = (end, form)
    if best or not joined:
        return best[1] if best else None
    # One word made of two, in a name only: "kingsnake".
    return max((word for word in table if len(word) > 3
                and re.search(rf"[a-z]{re.escape(word)}\b", text)),
               key=len, default=None)


def _number(said, what):
    found = re.search(_MANY + r"(?:[a-z\-]+,? )*?" + what + r"s?\b", said)
    if found:
        return _NUMBERS[found.group(1)]
    return 2 if re.search(rf"\b{what}s\b", said) else 0


def _colour(words):
    return next((c for c in _COLOURS if re.search(rf"\b{c}\b", words)), None)


def _near(said, what):
    """The words that lead up to `what` in its own clause."""
    found = re.search(rf"([a-z ,\-]*)\b{what}", said)
    return found.group(1).rsplit(" and it ", 1)[-1] if found else ""


def shape(species, description=""):
    """The body and the parts to draw `species` with, as plain values.

    Always has `body` (None when nothing says) and `eyes`. Every other key is
    there only when there is something to draw.
    """
    name = " ".join(str(species or "").lower().split())
    said = " ".join(str(description or "").lower().split())
    first = said.split(".")[0]
    # "A towering three-eyed gecko twisted into humanoid form" names its own
    # noun; a hand-written creature's is in its name.
    generated = re.match(
        r"(.*?) (?:twisted into humanoid form|composed of ([a-z \-]+))", first)
    noun, known = None, False
    folk = bool(re.search("twisted into humanoid", first))
    if generated:
        noun = _find(generated.group(1), _BODY_OF)
    if noun is None:
        bare = re.sub(r"^giant (?=.)", "", name)
        if _FOLK.search(bare) and not bare.startswith(("mer", "woman", "man")):
            folk = True
            bare = _FOLK.sub("", bare)
        noun = _find(bare, _BODY_OF, joined=True)
        if noun is None and folk:
            noun = "humanoid"
        known = noun is not None and bare.endswith(noun)
        if known:
            pass
        elif noun is None and said:
            noun = _find(re.sub(r"\bresembling .*|\blike .*", "", first), _KIN) \
                or _find(said, _KIN)
        elif said and re.match(r"(?:an?|the) (?:enormous|towering|gigantic|"
                               r"great|huge|very large) ", first):
            # A generated beast's race is "forgotten beast"; its noun is in
            # the sentence, whatever its race is called.
            told = _find(first.split(" with ")[0], _BODY_OF)
            noun = told or noun

    body = _KIN.get(noun)
    has = dict(part.partition("=")[::2] for part in _PARTS_OF.get(noun, ()))
    spec = {"body": body}
    for part, value in has.items():
        spec[part] = int(value) if value.isdigit() else value or True
    if folk and body != "person":
        # A gecko man is a person with a gecko's head, skin and tail.
        spec["head"], spec["body"] = body, "person"
        for part in ("neck", "rider", "tentacles", "humps"):
            spec.pop(part, None)
    parts = _said(said)
    if known:
        # The game's own animals: what is known of one beats what its sentence
        # leaves vague (a dragonfly's "wings"), and one tail is not news.
        if parts.get("tails") == 1:
            del parts["tails"]
        spec = {**parts, **spec}
    else:
        spec.update(parts)
    spec.setdefault("eyes", 2)
    if body == "bird" and spec.get("wings") and "stretched" not in said \
            and has.get("wings") != "skin":
        spec["wings"] = "feather"
    stuff = generated.group(2) if generated else None
    if stuff:
        spec["stuff"] = stuff.strip()
    if body is not None:
        spec["noun"] = noun
    return spec


def _said(said):
    """The parts a description spells out."""
    spec = {}
    eyes = re.search(r"\b(eyeless|one-eyed|two-eyed|three-eyed|four-eyed)\b", said)
    if eyes:
        spec["eyes"] = {"eyeless": 0, "one-eyed": 1, "two-eyed": 2,
                        "three-eyed": 3, "four-eyed": 4}[eyes.group(1)]
    for part in ("tail", "horn"):
        n = _number(said, part)
        if n and f"no {part}" not in said:
            near = _near(said, part)
            spec[part + "s"] = n
            spec[part + "size"] = ("long" if re.search("long|large|great", near)
                                   else "short")
    if re.search(r"\bwings?\b", said):
        near = _near(said, "wings?")
        spec["wings"] = ("feather" if "feather" in near else "insect"
                         if "lacy" in near else "skin")
        if "stretched skin" in said:
            spec["wings"] = "skin"
    shell = re.search(r"\b([a-z]+) shell\b", said)
    if shell:
        spec["shell"] = shell.group(1) if shell.group(1) in (
            "spiral", "broad", "round") else "round"
    if "trunk" in said:
        spec["trunk"] = "curled" if "curling" in _near(said, "trunk") else "short"
    for word, part in (("mandible", "mandibles"), ("antenna", "antennae"),
                       ("proboscis", "proboscis"), ("external ribs", "ribs"),
                       ("antler", "antlers"), ("tusk", "tusks")):
        if word in said:
            spec[part] = 2 if part == "tusks" else True
    warned = said.split("beware", 1)[1] if "beware" in said else ""
    if "web" in warned:
        spec["webs"] = True
    elif "sting" in warned:
        spec["sting"] = True
    elif "fire" in warned:
        spec["fumes"] = "fire"
    elif warned:
        spec["fumes"] = "venom"
    if re.search(r"emaciated|gaunt|skeletal|slender|skinny", said):
        spec["girth"] = "thin"
    elif re.search(r"bloated|obese|rotund|\bfat\b", said):
        spec["girth"] = "fat"
    skin = re.search(r"\bits ([a-z\- ]*?) ?(feathers|hair|fur|scales|skin|"
                     r"exoskeleton|chitin)\b", said)
    coat = re.search(r"feather|hair|fur\b|scal", said)
    if coat:
        spec["coat"] = {"feather": "feather", "hair": "hair", "fur": "hair",
                        "scal": "scale"}[coat.group(0)]
    colour = _colour(skin.group(1)) if skin else None
    if colour:
        spec["colour"] = colour
    glow = re.search(r"\beyes glow ([a-z ]+)", said)
    if glow and _colour(glow.group(1)):
        spec["glow"] = _colour(glow.group(1))
    return spec
