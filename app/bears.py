"""The heads players choose from, in the order the phones show them: group, then (file name in static/bears, what it is called)."""
GROUPS = [
    ("Movie stars", [("pilot", "Maverbear"), ("adventurer", "Indiana Bear"), ("boxer", "Rocky Bearboa"), ("commando", "Rambear"), ("cyborg", "The Bearminator"),
                     ("agent", "Bear. James Bear."), ("captain", "Captain Jack Bearrow"), ("monk", "Obi-Bear"), ("boywizard", "Hairy Pawter"),
                     ("superhero", "Superbear"), ("vigilante", "Batbear"), ("kungfu", "Bruce Bear"), ("roadwarrior", "Mad Bear"), ("mobboss", "The Grizzfather"), ("icequeen", "Let It Growl")]),
    ("Rock stars", [("rockking", "Elvis Pawsley"), ("glamrocker", "Bearie Bowie"), ("popstar", "Taylor Swiftpaw"), ("moonwalker", "Michael Bearson"),
                    ("rapper", "Notorious B.E.A.R."), ("reggae", "Bob Furley"), ("dj", "DJ Growl"), ("disco", "Disco Fever")]),
    ("Total weirdos", [("unicorn", "Not a Bear"), ("hotdog", "Frank"), ("shark", "Left Shark"), ("dino", "Bearasaurus"), ("grandma", "Gram Gram"), ("zombie", "Undead Fred"),
                       ("yeti", "Betty Yeti"), ("raspberry", "Razz"), ("robot", "Beartron"), ("astronaut", "Buzz Bearin"), ("viking", "Bjorn"), ("mermaid", "Under the Brrr")]),
    ("Game day", [("football", "Da Bear"), ("wrestler", "Hulk Growlgan"), ("snowboarder", "Shredder"), ("gamer", "Player One"),
                  ("ninja", "Ninjabear"), ("firefighter", "Hot Paws")]),
    ("Cabin crew", [("party", "Bash"), ("beanie", "Snowball"), ("cowboy", "Sheriff Cub"), ("cowgirl", "Dolly Pawton"), ("headphones", "Bass Bear"), ("trapper", "Fuzz"),
                    ("mohawk", "Blaze"), ("bow", "Rosie"), ("panda", "Bamboo"), ("crown", "King Cub"), ("queen", "Queen Bear"), ("chef", "Chef Grizz"), ("wizard", "Grizzard"),
                    ("pirate", "Pawbeard"), ("painter", "Bear Ross"), ("detective", "Sherlock Bear")]),
]
BEARS = {file: name for _, heads in GROUPS for file, name in heads}
