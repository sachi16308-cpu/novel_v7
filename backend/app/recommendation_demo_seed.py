"""Idempotently seed original, multilingual sample fiction for recommendation testing."""
from __future__ import annotations

import logging
from typing import Any, Callable

from .multilingual_recommendation_seed import build_multilingual_seed_stories

LOGGER = logging.getLogger("novel_app.recommendation_seed")
SEED_VERSION = "recommendation-demo-v4"

SEED_STORIES: tuple[dict[str, Any], ...] = (
    {
        "key": "atlas-of-quiet-tides",
        "title": "The Atlas of Quiet Tides",
        "author": "Alina Perera",
        "email": "seed-author-alina-perera@wingsaga.test",
        "country": "Sri Lanka",
        "language": "English",
        "genre": "Fantasy",
        "secondary_genre": "Adventure",
        "description": "On a coast where the sea remembers every promise, a young mapmaker charts a route that appears only at low tide. An original sample story created for Wingsaga recommendation testing.",
        "cover": "atlas-of-quiet-tides.jpg",
        "accent": "#347C78",
        "tags": ("coastal-magic", "mapmakers", "found-family"),
        "chapters": (
            ("The Unfinished Shore", "Mira found a blank island on her father's oldest chart, though every fisherman swore the place had a name. At dusk, the paper grew damp beneath her fingers. A line of blue ink moved across it like a tide finding its way home. She packed her compass, a lantern, and the promise she had never kept: to discover where her father vanished."),
            ("A Boat Without Bells", "At the harbor, an empty boat waited with fresh water in its hold and no bell on its mast. Sahan, the keeper's apprentice, recognized the painted mark from a story his grandmother refused to finish. They pushed off together. Behind them, the shore lights blinked out one by one, while ahead the sea opened a narrow road of silver."),
            ("The Island That Listened", "The island appeared only when Mira stopped asking the map for directions. Trees leaned toward every spoken name, and the sand returned old footprints before their owners arrived. Sahan heard his grandmother's lullaby in the leaves. Mira heard her father say, very softly, that a map could guide a traveler but could never choose the destination."),
            ("The Promise Below", "Under a hill of smooth black stones they found a tide pool deep enough to hold a night sky. Mira's compass pointed down. Her father's voice rose from the water, not trapped but waiting: he had stayed to keep the island from swallowing the harbor. The current strengthened as the moon climbed. Mira understood the map wanted a choice, not a rescue."),
            ("A Shore Drawn Together", "Mira drew a second path beside the island, linking it to the harbor without erasing the sea between them. Sahan added the old lullaby as a boundary mark. The water softened; her father stepped onto the sand, older and smiling. At dawn the island remained on the chart. Its newest line ended not at a destination, but at home."),
        ),
    },
    {
        "key": "paper-moons-lagos",
        "title": "Paper Moons Over Lagos",
        "author": "Tobi Akinyemi",
        "email": "seed-author-tobi-akinyemi@wingsaga.test",
        "country": "Nigeria",
        "language": "English",
        "genre": "Romance",
        "secondary_genre": "Contemporary Fiction",
        "description": "Two rival night-market lantern makers discover that the notes inside their paper moons are answering each other. An original sample story created for Wingsaga recommendation testing.",
        "cover": "paper-moons-lagos.jpg",
        "accent": "#E47A58",
        "tags": ("slow-burn", "night-market", "letters"),
        "chapters": (
            ("The Wrong Delivery", "Every Friday, Kemi folded a paper moon and hung it above her stall. One evening a stranger returned hers with a handwritten apology tucked inside. He had mistaken her lantern for his own and added a note about the rain. Kemi wrote back that the rain was not the problem; his crooked moon was."),
            ("Ink in the Rain", "Dayo sold carved wooden stars two stalls away and had never spoken to Kemi beyond the price of glue. Their notes became a private weather report: rain, heat, a stubborn generator, a song heard from the bus stop. On market night, the power failed. Dayo brought a lamp, and Kemi saw that his smile was less crooked than his lantern."),
            ("The Empty Stall", "A rumor spread that the night market would lose its place to a new road. Kemi stopped making moons, certain that temporary things deserved no decoration. Dayo found her table bare and left no note. Instead, he carried her folded lanterns through the crowd, asking every vendor to hang one where the road planners would see."),
            ("A Map of Lights", "By midnight, a hundred paper moons floated above the stalls. Their makers had written their own names inside, turning the market into a map of people who would not disappear quietly. Kemi found Dayo beneath the brightest one. He admitted he had been afraid to ask her to stay for a morning that might not come."),
            ("Morning, Unfolded", "The vendors met the planners at sunrise with their lantern map and a proposal for a safer market street. The plan was not perfect, but it gave the neighborhood a voice. Kemi and Dayo folded one final moon together, leaving it blank. This time, they would write the next message face to face."),
        ),
    },
    {
        "key": "last-train-cedar-bay",
        "title": "The Last Train to Cedar Bay",
        "author": "Mira Chen",
        "email": "seed-author-mira-chen@wingsaga.test",
        "country": "Canada",
        "language": "English",
        "genre": "Mystery",
        "secondary_genre": "Literary Fiction",
        "description": "A winter station clerk investigates a passenger whose name appears on a train that stopped running twenty years ago. An original sample story created for Wingsaga recommendation testing.",
        "cover": "last-train-cedar-bay.jpg",
        "accent": "#567A91",
        "tags": ("small-town-mystery", "winter", "family-secrets"),
        "chapters": (
            ("Platform Four", "At 11:17 each night, the closed platform clock chimed once. Nora, the station clerk, had blamed its wiring until a ticket appeared beneath the glass: one fare to Cedar Bay, dated tomorrow, signed with her missing brother's initials. The route had been discontinued before she was born. Outside, fresh snow covered every track except one."),
            ("The Passenger List", "The archive held no train schedule for Cedar Bay, only a box of passenger lists from the year the line closed. One name had been carefully cut from every page. Nora asked retired conductor Ellis, who recognized the handwriting as their father's. He said the last train had carried more than passengers; it had carried a promise the family never discussed."),
            ("A Signal in Snow", "Nora followed a red signal lamp beyond the station fence. It blinked beside an abandoned switch, where a fresh boot print ended at a locked signal cabinet. Ellis brought the key and the truth: their father had hidden a letter there after the railway blamed a worker for an accident. The letter named the person who had changed the track."),
            ("The Missing Name", "The letter cleared the worker and revealed that Nora's brother had left town to find him, not to abandon her. Ellis had helped keep the secret because he feared another scandal. The clock chimed again. Nora opened the cabinet and found a second ticket, this one addressed to her, with a note asking her to meet the train together."),
            ("Cedar Bay, at Dawn", "No train came through the snow. Instead, Nora and Ellis took the first bus to Cedar Bay and found her brother repairing the old station roof. He had kept their father's letter safe until someone was ready to read it. The mystery ended not with a timetable, but with three people sitting down to breakfast and finally saying what they knew."),
        ),
    },
    {
        "key": "orchard-borrowed-hours",
        "title": "The Orchard of Borrowed Hours",
        "author": "Elias Morgan",
        "email": "seed-author-elias-morgan@wingsaga.test",
        "country": "United States",
        "language": "English",
        "genre": "Science Fiction",
        "secondary_genre": "Time Travel",
        "description": "A botanist discovers that the fruit in an abandoned orchard ripens one hour in the future—and each taste costs a memory. An original sample story created for Wingsaga recommendation testing.",
        "cover": "orchard-borrowed-hours.jpg",
        "accent": "#A16A43",
        "tags": ("time-loop", "memory", "climate-fiction"),
        "chapters": (
            ("The Clockwork Apple", "The orchard had been fenced since the drought, but one apple tree kept growing. June picked a green fruit at noon and watched its skin turn red exactly one hour later. The bite tasted of cinnamon and the summer her mother taught her to swim. By evening, June could no longer remember the lesson."),
            ("A Harvest of Minutes", "June tested the tree with a notebook, a pocket watch, and her brother's old camera. Every fruit showed her a small future: a rainstorm, a broken fence, a letter arriving. Each glimpse took a memory, never the same kind twice. Her neighbor Tomas asked her to stop before she traded away the reason she had come."),
            ("The Dry Year", "A county survey revealed the orchard's underground spring would be diverted by a new road. June saw the flood that could save it, but the vision cost her the sound of her mother's laugh. Tomas found the notebook and proposed a different plan: map the water, show the town, and let people choose without borrowing tomorrow."),
            ("One Unspent Hour", "The town gathered under the tree as surveyors marked the road. June kept one fruit untouched and told them what the orchard had shown her. Tomas brought the well records; neighbors brought old photographs of the spring. Their evidence changed the route. No one needed a prophecy when they had each other and the facts."),
            ("Fruit for the Present", "At harvest, the tree bore ordinary apples. June could not remember the swimming lesson, but her brother described it until she could picture the blue water. She planted a sapling beside the spring and set her watch to noon. The future still mattered, she decided, but the present was where people could actually care for it."),
        ),
    },
    {
        "key": "saltline-signal",
        "title": "Saltline Signal",
        "author": "Noor Rahman",
        "email": "seed-author-noor-rahman@wingsaga.test",
        "country": "Bangladesh",
        "language": "English",
        "genre": "Thriller",
        "secondary_genre": "Adventure",
        "description": "A coastal radio operator receives a distress call from a village missing from every official flood map. An original sample story created for Wingsaga recommendation testing.",
        "cover": "saltline-signal.jpg",
        "accent": "#2F6F73",
        "tags": ("coastal-thriller", "radio", "survival"),
        "chapters": (
            ("Three Taps", "At the night radio desk, Asha heard three taps between weather reports. The voice that followed named a village omitted from the new flood map and gave a tide reading that made no sense. Her supervisor called it interference. Asha recognized the caller's phrase from a school atlas her grandmother had kept."),
            ("The Blank Channel", "She traced the signal to an old relay tower near the river mouth. The tower log showed that someone had disabled the emergency channel before the storm season. Her friend Rafi, a mechanic, found fresh footprints in the mud. They copied the records before the power failed and the station went silent."),
            ("A Line on the Water", "The river rose faster than the forecast. Asha and Rafi launched a small survey boat, following the radio's faint pulse through floating reeds. A hand-drawn chart revealed the missing village behind a sandbar. The official map had erased it to make room for a planned development, not because the people had moved."),
            ("The Listening Room", "In the village school, families had built a transmitter from spare parts. Their repeated warnings had been ignored because their location was absent from the system. Asha restored the relay and broadcast the tide readings with the names of the people who measured them. The warning reached the district just before the road flooded."),
            ("Every Village on the Map", "The storm passed without taking the school. Asha submitted the copied tower log and the community's measurements to an independent newsroom. The maps were corrected, though the investigation continued. At the radio desk, she kept the three taps as a test signal: a reminder that listening is part of keeping people safe."),
        ),
    },
    {
        "key": "small-gods-platform",
        "title": "Small Gods of the Platform",
        "author": "Ananya Rao",
        "email": "seed-author-ananya-rao@wingsaga.test",
        "country": "India",
        "language": "English",
        "genre": "Literary Fiction",
        "secondary_genre": "Drama",
        "description": "Commuters leave tiny offerings at a station bench, and a new cleaner learns the stories behind them. An original sample story created for Wingsaga recommendation testing.",
        "cover": "small-gods-platform.jpg",
        "accent": "#B37B4B",
        "tags": ("everyday-magic", "community", "city-life"),
        "chapters": (
            ("The Red Thread", "Every morning, Leela swept a red thread from the same station bench. Every evening, someone tied it back. She assumed it was a prank until a child left a paper boat beside it and whispered a name. The station's regulars had made a quiet ritual for people who needed to be remembered."),
            ("The Tea Seller's Coin", "A tea seller placed a coin under the bench after his last customer went home. He told Leela it belonged to a woman who had once paid for a stranger's medicine. The woman had moved away, but the coin kept arriving. Leela began to record each offering instead of sweeping it into the bin."),
            ("A Bench in the Rain", "When heavy rain flooded the entrance, the regulars gathered beneath the platform awning. They shared umbrellas, phone chargers, and the stories attached to their small objects. Leela learned that the bench had been the meeting place for a neighborhood reading group, scattered when the old library closed."),
            ("Names in the Notebook", "Leela found the reading group's notebook in a station locker. Its pages held borrowed titles, recipes, and messages to people who had not yet arrived. She asked the station manager for permission to set up a weatherproof shelf. The manager said no at first, then noticed how many commuters were already waiting together."),
            ("A Shelf for Strangers", "A shelf appeared beside the bench, filled with books and a jar for notes. The red thread moved to its handle. Leela still swept each morning, but now she left the little offerings in place until their owners returned. Nothing supernatural happened. Somehow, the station felt less lonely anyway."),
        ),
    },
    {
        "key": "ember-street-radio",
        "title": "Ember Street Radio",
        "author": "Wanjiku Njoroge",
        "email": "seed-author-wanjiku-njoroge@wingsaga.test",
        "country": "Kenya",
        "language": "English",
        "genre": "Magical Realism",
        "secondary_genre": "Contemporary Fiction",
        "description": "A repair shop radio begins playing messages from neighbors before they know they need to hear them. An original sample story created for Wingsaga recommendation testing.",
        "cover": "ember-street-radio.jpg",
        "accent": "#C45E37",
        "tags": ("magical-realism", "neighborhood", "music"),
        "chapters": (
            ("Static at Seven", "At seven each evening, the radio in Nia's repair shop played a voice that belonged to someone on Ember Street. The first message was a grandmother asking for a second cup of tea, though she lived alone. Nia delivered it. By the time she returned, the radio was quietly humming an unfamiliar tune."),
            ("The Tune on the Roof", "A schoolboy heard his own whistle in the broadcast and followed it to the rooftop garden. He found a cracked water pipe soaking the seedlings. Nia fixed it with a borrowed wrench. The radio had not predicted a disaster; it had repeated a sound the boy already made whenever he worried."),
            ("A Voice Missing", "One evening the radio offered only static. Nia realized the voice she expected belonged to Mr. Otieno, who had closed his tailor shop and stopped answering the door. She carried the radio outside. Neighbors brought soup, a chessboard, and a repaired stool, staying without demanding an explanation."),
            ("The Quiet Broadcast", "Mr. Otieno finally opened the door and said his hands hurt too much to sew. Nia found a younger tailor willing to share the shop, while the neighbors helped rearrange the worktable. The radio remained silent throughout. Nobody needed it to tell them what kindness sounded like."),
            ("A Street in Harmony", "The broadcasts returned as ordinary songs chosen by the people who visited the repair shop. Nia kept the radio beside the open window, where anyone could add a tune. Ember Street learned to listen to itself. Some evenings there was music; other evenings there was only the comfortable noise of people nearby."),
        ),
    },
    {
        "key": "glass-mapmaker",
        "title": "The Glass Mapmaker",
        "author": "Oliver Reed",
        "email": "seed-author-oliver-reed@wingsaga.test",
        "country": "United Kingdom",
        "language": "English",
        "genre": "Fantasy",
        "secondary_genre": "Mystery",
        "description": "A young artisan finds a city hidden in the reflections of antique windows and must decide who gets to see it. An original sample story created for Wingsaga recommendation testing.",
        "cover": "glass-mapmaker.jpg",
        "accent": "#47718E",
        "tags": ("hidden-city", "artisans", "secret-history"),
        "chapters": (
            ("The Window with No Street", "Every pane in the old workshop reflected a different London street. Mara knew them all except one: a narrow lane with no door, where a lamp burned in daylight. Her mentor called it a flaw in the glass. When the lamp blinked three times, a folded map appeared on her workbench."),
            ("Silver Lines", "The map could be read only through the window, and its streets shifted whenever Mara tried to copy them. A historian named Finch recognized the marks as the vanished district of Bellweather. He claimed the district had been sealed to protect its residents from a fire that never appeared in the city records."),
            ("A Door in the Reflection", "Mara touched the silver line and stepped through the reflection into Bellweather. Its houses were intact, but every room held a frozen moment: a kettle before boiling, a letter before sending. Finch followed, hoping to find his ancestor's name. The district began to fade as soon as they entered."),
            ("The Missing Record", "They discovered the fire had been prevented by residents who broke the glass barrier from within. The city archive had erased their names to hide the failure of its officials. Finch wanted to publish the record immediately. Mara asked the living descendants first, and they chose to tell the story together."),
            ("Windows Open", "Mara repaired the district's main window with clear glass rather than silver. Bellweather returned to the ordinary street, where its descendants held an open archive in the old workshop. Finch added the missing names to the city records. Mara kept one map, not as a secret, but as proof that a reflection can be a door."),
        ),
    },
    {
        "key": "red-comets-sleep",
        "title": "Where the Red Comets Sleep",
        "author": "Keiko Tanaka",
        "email": "seed-author-keiko-tanaka@wingsaga.test",
        "country": "Japan",
        "language": "English",
        "genre": "Science Fiction",
        "secondary_genre": "Young Adult",
        "description": "A trainee astronomer spots a repeating signal in the tail of a comet and discovers a message from an earlier mission. An original sample story created for Wingsaga recommendation testing.",
        "cover": "red-comets-sleep.jpg",
        "accent": "#684B7F",
        "tags": ("space", "first-contact", "coming-of-age"),
        "chapters": (
            ("A Red Pixel", "During her final observatory shift, Emi noticed one red pixel moving against the comet's tail. It appeared every nine minutes and vanished from every public image. Her mentor called it sensor noise. Emi checked the raw files and found the same pattern in data recorded by a probe that had gone silent decades ago."),
            ("The Old Probe", "The probe's archive contained a short sequence of numbers, then a blank section. Emi decoded the sequence as a set of coordinates inside the comet's dust cloud. Her team argued over whether to report it. The launch window was closing, and Emi feared that a mistake would end her chance to join the mission."),
            ("Dust and Static", "A small instrument sent toward the comet returned a pulse in the same nine-minute rhythm. The signal was not a voice, but a pattern repeating around a pocket of unusually warm dust. The team found the old probe's transmitter still operating, powered by sunlight reflected from ice. Someone had designed it to keep asking for an answer."),
            ("An Answer in Numbers", "Emi proposed sending the probe's original coordinate sequence back, with a new line showing the team had heard it. The pulse changed after the transmission: three short flashes, then a long pause. Her mentor admitted the old mission had been abandoned after budget cuts, not because it failed. Emi added the full record to the public archive."),
            ("The Next Window", "The comet passed beyond the observatory's range, carrying the little transmitter with it. Emi earned a place on the next mission, but the best part was seeing the data released for everyone to study. She saved the red pixel as her desktop image. It no longer looked like noise; it looked like someone patiently knocking."),
        ),
    },
    {
        "key": "the-monsoon-postcard",
        "title": "The Monsoon Postcard",
        "author": "Piumi Jayawardena",
        "email": "seed-author-piumi-jayawardena@wingsaga.test",
        "country": "Sri Lanka",
        "language": "Sinhala",
        "genre": "Mystery",
        "secondary_genre": "Family Drama",
        "description": "කාලයක් නොලැබුණු තැපැල්පතක් ගමක වැසුණු දුම්රිය ස්ථානයේ රහසක් හෙළි කරයි. නිර්මාණාත්මක නිර්මාල් කතාවක්; Wingsaga නිර්දේශ පරීක්ෂණ සඳහා.",
        "cover": "monsoon-postcard.jpg",
        "accent": "#3B8075",
        "tags": ("sinhala-fiction", "family-secret", "monsoon"),
        "chapters": (
            ("වැසි දවසේ ලිපිය", "අමායාගේ නිවසට ලිපි බෙදූ පෙට්ටියකින් අවුරුදු විස්සක් පැරණි තැපැල්පතක් හමු විය. එහි ලිපිනය දුම්රිය ස්ථානයක් වූ නමුත් එම ස්ථානය දැන් වසා දමා ඇත. පිටුපස ලියා තිබුණේ එකම වාක්‍යයකි: “අන්තිම දුම්රියට කලින් ඇවිත් මාව හමුවන්න.” අත්සන ඇගේ අතුරුදන් වූ මාමාගේය."),
            ("වසා දැමූ වේදිකාව", "අමායා පැරණි ස්ථානයට ගිය විට වේදිකාවේ ඔරලෝසුව නවතා තිබුණේ හතයි දහයටය. වැසි ජලයෙන් තෙත් වූ බිත්තියේ කුඩා ලකුණක් තිබුණි. එය පවුලේ පැරණි ඡායාරූපයකත් තිබෙන බව ඇයට මතක් විය. ගමේ පුස්තකාලයාධිපති සිරිසේන මහතා, එම ලකුණ පැරණි තැපැල් මාර්ගයක් පෙන්වන බව කීවේය."),
            ("නැතිවූ පෙට්ටිය", "ඔවුහු ස්ථානය අසල තිබූ ගබඩාව සොයා ගත්හ. එහි හිස් තැපැල් පෙට්ටියක් සහ ඉවත් කළ ලේබලයක් තිබුණි. ලේබලය යටින් අමායාගේ මිත්තණියගේ නම දිස් විය. ඇය පවුලේ ලිපි කිසිවක් නොලැබුණු බව කියා තිබුණත්, පෙට්ටියේ තිබූ ලේඛනයෙන් ඒවා වෙනත් ගමකට යවා ඇති බව පෙනුණි."),
            ("සඟවා තිබූ හඬ", "මිත්තණිය පැරණි ලිපි විවෘත කළාය. ඒවායේ මාමා ගමෙන් පලා ගොස් නැති බවත්, ගංවතුරෙන් පසු නැවත පැමිණීමට ලිපි ලියා ඇති බවත් තිබුණි. ලිපි බෙදූ සේවකයා ඔහුගේ පණිවිඩ සඟවා තිබුණේ පවුලේ ඉඩම විකිණීම නවත්වන්නටය. අමායාට කෝපයක් ඇති වූවත්, ඇයට දැන් සොයා යා හැකි නිවැරදි මඟක් තිබුණි."),
            ("දුම්රිය නැවත එයි", "මාමා ජීවත්ව සිටියේ මුහුදුබඩ ගමකය. ඔහුට ආපසු එන්නට අවස්ථාවක් නොලැබුණු බව ඔහු පැවසීය. පවුලේ අය ස්ථානයේදී එකතු වී, පැරණි ලිපි සියල්ල කියවූහ. ඔරලෝසුව අලුත්වැඩියා කිරීමට ගමේ තරුණයන් ඉදිරිපත් විය. වැසි නතර වන විට එහි කටුව හතයි දහය පසු කර ගමන් කළේය."),
        ),
    },
    {
        "key": "library-beneath-moon",
        "title": "நிலவின் கீழ் நூலகம்",
        "author": "Arul Selvan",
        "email": "seed-author-arul-selvan@wingsaga.test",
        "country": "India",
        "language": "Tamil",
        "genre": "Fantasy",
        "secondary_genre": "Adventure",
        "description": "நிலவொளி படும்போது மட்டும் திறக்கும் நூலகத்தில், ஒரு சிறுமி தன் ஊரின் மறக்கப்பட்ட கதைகளைத் தேடுகிறாள். Wingsaga பரிந்துரை சோதனைக்காக உருவாக்கப்பட்ட புதிய கற்பனைக் கதை.",
        "cover": "library-beneath-moon.jpg",
        "accent": "#78629B",
        "tags": ("tamil-fiction", "hidden-library", "myth"),
        "chapters": (
            ("நீலக் கதவு", "மீனா பழைய கிணற்றருகே நீலக் கதவை கண்டாள். பகலில் அது கல்லாகத் தெரிந்தது; முழுநிலவில் மட்டும் அதன் மேல் எழுத்துகள் ஒளிர்ந்தன. கதவைத் திறந்தபோது கீழே நீண்ட படிக்கட்டுகள் இருந்தன. ஒவ்வொரு படியிலும் ஒரு பெயர் பொறிக்கப்பட்டிருந்தது. கடைசிப் பெயர் அவளுடைய பாட்டியின் பெயர்."),
            ("மறந்த புத்தகம்", "நூலகத்தில் தூசிபடிந்த புத்தகங்கள் இல்லை; அவை மெதுவாக மூச்சுவிடுவது போல ஒலி எழுப்பின. நூலகக் காவலர் கதிர், மக்கள் மறந்த கதைகள்தான் இங்கே தங்கும் என்றார். மீனா பாட்டியின் பெயருள்ள புத்தகத்தைத் திறந்தாள். அதில் அவளுடைய ஊரை வெள்ளத்திலிருந்து காப்பாற்றிய பழைய ஏரியின் வரைபடம் இருந்தது."),
            ("ஏரியின் பாடல்", "மீனா கதிருடன் ஊருக்குத் திரும்பி வரைபடத்தை காட்டினாள். புதிய சாலை ஏரியின் நீர்வழியை மூடப்போகிறது என்பதை அவர்கள் கண்டனர். ஊர் மக்கள் அதை புராணம் என்று நினைத்தனர். பாட்டி மட்டும் வரைபடத்தில் இருந்த பாடலை அடையாளம் கண்டாள். சிறு வயதில் அவள் அந்தப் பாடலை ஏரிக்கரையில் கேட்டதாகச் சொன்னாள்."),
            ("நீரின் நினைவு", "அவர்கள் ஏரியின் பழைய வாய்க்காலைக் கண்டுபிடித்தனர். அதன் மீது கட்டப்பட்டிருந்த சுவர் தண்ணீரின் வழியை மாற்றியது. மக்கள் சேர்ந்து சுவரில் சிறிய திறப்புகளை உருவாக்கினர். மழை பெய்தபோது, நீர் மீண்டும் ஏரிக்குள் சென்றது. அந்த இரவு நூலகத்தில் பாட்டியின் புத்தகம் ஒளிர்ந்து, அதன் கடைசிப் பக்கம் புதிதாக எழுதப்பட்டது."),
            ("கதைகள் திறக்கும் கதவு", "ஊர் மக்கள் நூலகத்தின் கதையை குழந்தைகளுக்கு சொல்லத் தொடங்கினர். மீனா புத்தகத்தை மீண்டும் அலமாரியில் வைத்தாள்; அது இப்போது மூடிக்கொள்ளவில்லை. கதிர், எல்லா கதைகளையும் காப்பாற்ற முடியாது என்றார். ஆனால் அவற்றைக் கேட்பவர்கள் இருந்தால், அவை வழி காட்டும். நிலவு மறைந்தபோதும் நீலக் கதவு அங்கேயே இருந்தது."),
        ),
    },
    {
        "key": "cartas-del-faro",
        "title": "Las Cartas del Faro",
        "author": "Sofía Reyes",
        "email": "seed-author-sofia-reyes@wingsaga.test",
        "country": "Mexico",
        "language": "Spanish",
        "genre": "Romance",
        "secondary_genre": "Historical Fiction",
        "description": "Una archivista encuentra cartas de amor sin enviar en un faro cerrado y decide reunir a quienes aún recuerdan su historia. Relato original para probar las recomendaciones de Wingsaga.",
        "cover": "cartas-del-faro.jpg",
        "accent": "#C47A52",
        "tags": ("ficcion-espanola", "cartas", "segunda-oportunidad"),
        "chapters": (
            ("La caja azul", "Lucía llegó al faro para catalogar sus objetos antes de la restauración. En un cajón encontró una caja azul con cartas fechadas durante una antigua tormenta. Todas estaban dirigidas a Mateo, pero ninguna había sido enviada. La última decía que alguien volvería cuando la luz pudiera encenderse otra vez."),
            ("La tinta y la sal", "El papel conservaba olor a sal y una firma casi borrada: Elena. Lucía preguntó en el pueblo y descubrió que Elena había sido la primera guardiana del faro. Mateo, un pescador, se marchó después de una discusión que nadie recordaba completa. La nieta de Elena todavía vivía junto al puerto."),
            ("Una luz prestada", "El faro no funcionaba desde hacía años. Lucía pidió ayuda a Tomás, un electricista que conocía cada escalera del edificio. Mientras reparaban el mecanismo, él contó que su abuelo hablaba de una mujer que escribía cartas para mantener encendida la luz durante la tormenta."),
            ("La carta que faltaba", "La nieta de Elena encontró un sobre guardado en un libro de cuentas. Nunca llegó al cajón porque Mateo había regresado antes de que Elena pudiera terminarla. La carta no pedía perdón; explicaba el miedo que ninguno se había atrevido a nombrar. Lucía entendió que la historia había sobrevivido porque alguien guardó ambas versiones."),
            ("Cuando volvió la luz", "El faro se encendió al anochecer, y el pueblo subió por el camino para verlo. Lucía dejó las cartas en el archivo público, con permiso de la familia. Tomás se quedó a su lado, sin prometer nada que no pudiera cumplir. La luz giró sobre el mar y encontró, por fin, una casa abierta."),
        ),
    },
    {
        "key": "hindi-river-of-missing-names",
        "title": "गुमनाम नदी",
        "author": "काव्या शर्मा",
        "email": "seed-author-kavya-sharma@wingsaga.test",
        "country": "India",
        "language": "Hindi",
        "genre": "Mystery",
        "secondary_genre": "Family Drama",
        "description": "पुराने घाट पर मिली डायरी एक सूखी नदी और गाँव के भूले हुए नामों का रहस्य खोलती है।",
        "cover": "monsoon-postcard.jpg",
        "accent": "#3B8075",
        "tags": ("hindi-fiction", "river-mystery", "family"),
        "chapters": (
            ("पुराना घाट", "मीरा को बंद पड़े घाट की सीढ़ियों पर एक भीगी डायरी मिली। हर पन्ने पर नदी के किनारे बसे घरों के नाम थे, जबकि नक्शे में वे घर कभी मौजूद ही नहीं थे।"),
            ("सूखी धारा", "गाँव के बुज़ुर्ग ने बताया कि नदी का रास्ता रातोंरात नहीं बदला था। पुराने पुल के नीचे पत्थरों पर बने निशान किसी ने जान-बूझकर ढक दिए थे।"),
            ("नक्शे की स्याही", "मीरा ने अपने मित्र कबीर के साथ पंचायत के अभिलेख देखे। वहाँ से हटाए गए परिवारों की सूची मिली, और हर नाम डायरी के अगले पन्ने पर भी था।"),
            ("आवाज़ लौट आई", "बरसात में पुल के पास मिट्टी खिसकी तो पुरानी नहर का रास्ता दिखाई दिया। गाँव वालों ने मिलकर पानी की राह साफ की और छिपे हुए अभिलेख सबके सामने रखे।"),
            ("नदी का नाम", "नदी फिर से खेतों तक पहुँची और मीरा ने सभी परिवारों के नाम नए नक्शे में लिखे। घाट अब बंद नहीं था; वहाँ हर शाम लोग अपनी कहानियाँ सुनाने आते थे।"),
        ),
    },
    {
        "key": "bengali-lantern-library",
        "title": "জোনাকির পাঠাগার",
        "author": "মেঘলা সেন",
        "email": "seed-author-meghla-sen@wingsaga.test",
        "country": "India",
        "language": "Bengali",
        "genre": "Fantasy",
        "secondary_genre": "Community",
        "description": "একটি নদীপাড়ের গ্রামে জোনাকির আলোয় খোলা পাঠাগার হারিয়ে যাওয়া বই আর মানুষের স্মৃতি ফিরিয়ে আনে।",
        "cover": "atlas-of-quiet-tides.jpg",
        "accent": "#347C78",
        "tags": ("bengali-fiction", "magical-library", "community"),
        "chapters": (
            ("আলোর জানালা", "বন্যার পর নীলা স্কুলঘরে এক বাক্স বই পেল। সন্ধ্যা নামতেই পাতার ফাঁকে জোনাকি জ্বলে উঠল, আর প্রতিটি আলো তাকে গ্রামের এক পুরোনো বাড়ির দিকে পথ দেখাল।"),
            ("হারানো নাম", "বইগুলোর ভেতরে লেখা ছিল যেসব পরিবারের নাম কেউ আর মনে রাখে না। নীলা ও রুদ্র বাড়ি বাড়ি গিয়ে গল্প শুনল, কিন্তু কেউ জানত না বাক্সটি কে সেখানে রেখেছিল।"),
            ("নদীর ওপারে", "একটি মানচিত্রে নদীর ওপারে বন্ধ হয়ে যাওয়া পাঠাগারের চিহ্ন ছিল। মাঝি হরেন তাদের সেখানে নিয়ে গেলেন; ভাঙা তাকের নিচে তাঁরা বই ফেরত দেওয়ার পুরোনো খাতা পেল।"),
            ("পাতার সেতু", "গ্রামের লোকেরা নিজেদের বই ও স্মৃতি ভাগ করে নিল। বৃষ্টিতে কাগজের মানচিত্র নষ্ট হলেও সবাই মিলে নদীর তীরে নতুন পাঠাগারের ঘর বানাল।"),
            ("জোনাকির আলো", "পাঠাগার খুলতেই শিশুরা প্রথম বই ধার নিল। রাতে জানালার পাশে জোনাকি জ্বলল, আর নীলা বুঝল—গল্প যতদিন পড়া হয়, ততদিন কেউ সত্যিই হারায় না।"),
        ),
    },
    {
        "key": "urdu-blue-roof-letters",
        "title": "نیلی چھت کے خط",
        "author": "عائشہ نور",
        "email": "seed-author-aisha-noor@wingsaga.test",
        "country": "Pakistan",
        "language": "Urdu",
        "genre": "Romance",
        "secondary_genre": "Literary Fiction",
        "description": "ایک پرانی چھت پر ملنے والے خط دو خاندانوں کے درمیان برسوں سے خاموش پڑی دوستی کو پھر سے جگاتے ہیں۔",
        "cover": "last-train-cedar-bay.jpg",
        "accent": "#567A91",
        "tags": ("urdu-fiction", "letters", "second-chance"),
        "chapters": (
            ("پہلا لفافہ", "حرا کو نیلی چھت کے کونے میں ایک پرانا خط ملا جس پر اس کے دادا کا نام لکھا تھا۔ خط میں اگلی بارش سے پہلے واپس آنے کا وعدہ تھا۔"),
            ("خاموش گلی", "وہ خط لے کر پڑوسی دکان دار زین کے پاس گئی۔ اس کے خاندان کے صندوق میں اسی لکھائی کا جواب محفوظ تھا، مگر دونوں گھر برسوں سے ایک دوسرے سے بات نہیں کرتے تھے۔"),
            ("بارش کی شام", "حرا اور زین نے دونوں خطوط کی تاریخیں ملائیں تو معلوم ہوا کہ ایک غلط خبر نے دو دوستوں کو جدا کیا تھا۔ چھت پر بارش شروع ہوئی اور لفافے کی مہر صاف دکھائی دینے لگی۔"),
            ("جواب کا راستہ", "دونوں خاندانوں نے پرانے رجسٹر دیکھے اور حقیقت سب کے سامنے آئی۔ کسی نے الزام نہیں دہرایا؛ ہر شخص نے اپنی یاد کا ایک حصہ سنایا۔"),
            ("کھلا دروازہ", "اگلی صبح چھت پر چائے رکھی گئی اور دونوں خاندان ایک ساتھ بیٹھے۔ حرا نے زین کو نیا خط دیا، اس بار کوئی وعدہ نہیں—صرف ایک دعوت۔"),
        ),
    },
    {
        "key": "marathi-rain-bus",
        "title": "पावसाची शेवटची बस",
        "author": "अनघा देशमुख",
        "email": "seed-author-anagha-deshmukh@wingsaga.test",
        "country": "India",
        "language": "Marathi",
        "genre": "Adventure",
        "secondary_genre": "Mystery",
        "description": "डोंगरवाटेवरील शेवटची बस एका गावाला विस्मृतीत गेलेल्या पाणवठ्याशी जोडते.",
        "cover": "orchard-borrowed-hours.jpg",
        "accent": "#A16A43",
        "tags": ("marathi-fiction", "monsoon", "mountain-mystery"),
        "chapters": (
            ("शेवटचा थांबा", "मुक्ताला पावसाळी संध्याकाळी जुन्या बसचे तिकीट सापडले. त्या मार्गावर बस बंद होऊन वीस वर्षे झाली होती, तरी तिकिटावर उद्याची तारीख होती."),
            ("डोंगरातील खूण", "ती चालक विठ्ठलसोबत जुन्या रस्त्याने निघाली. दगडांवर रंगवलेली निळी खूण प्रत्येक वळणावर दिसत होती आणि नकाशात नसलेल्या पायवाटेकडे नेत होती."),
            ("विसरलेला झरा", "पायवाटेच्या शेवटी गावकऱ्यांनी बुजवलेला झरा दिसला. जुन्या कागदांतून कळले की रस्ता बांधताना पाण्याचा प्रवाह बंद केला गेला होता."),
            ("पाण्याचा आवाज", "मुक्ताने गावकऱ्यांना पुरावे दाखवले. सर्वांनी मिळून दगड बाजूला केले आणि झऱ्याचे पाणी पुन्हा खालील शेतांकडे वाहू लागले."),
            ("नवा मार्ग", "गावाने बसचा जुना मार्ग पुन्हा सुरू करण्याचा निर्णय घेतला. मुक्ताने पहिले तिकीट जपून ठेवले—गावाला परत जोडणाऱ्या प्रवासाची आठवण म्हणून."),
        ),
    },
    {
        "key": "punjabi-star-well",
        "title": "ਤਾਰਿਆਂ ਵਾਲਾ ਖੂਹ",
        "author": "ਗੁਰਲੀਨ ਕੌਰ",
        "email": "seed-author-gurleen-kaur@wingsaga.test",
        "country": "India",
        "language": "Punjabi",
        "genre": "Fantasy",
        "secondary_genre": "Family Drama",
        "description": "ਪਿੰਡ ਦੇ ਪੁਰਾਣੇ ਖੂਹ ਵਿੱਚ ਦਿਖਦੇ ਤਾਰੇ ਇੱਕ ਕੁੜੀ ਨੂੰ ਆਪਣੇ ਪਰਿਵਾਰ ਦੀ ਭੁੱਲੀ ਹੋਈ ਕਹਾਣੀ ਤੱਕ ਲੈ ਜਾਂਦੇ ਹਨ।",
        "cover": "small-gods-platform.jpg",
        "accent": "#B37B4B",
        "tags": ("punjabi-fiction", "family-legend", "stargazing"),
        "chapters": (
            ("ਖੂਹ ਦੀ ਰੌਸ਼ਨੀ", "ਸਿਮਰਨ ਨੇ ਸੁੱਕੇ ਖੂਹ ਵਿੱਚ ਅਸਮਾਨ ਦੇ ਤਾਰੇ ਵੇਖੇ, ਹਾਲਾਂਕਿ ਬੱਦਲ ਛਾਏ ਹੋਏ ਸਨ। ਤਲ ਵਿੱਚ ਇੱਕ ਪਿੱਤਲ ਦੀ ਤਖ਼ਤੀ ਪਈ ਸੀ ਜਿਸ ਉੱਤੇ ਉਸਦੇ ਪਰਦਾਦੇ ਦਾ ਨਾਮ ਸੀ।"),
            ("ਪੁਰਾਣੀ ਡਾਇਰੀ", "ਦਾਦੀ ਨੇ ਦੱਸਿਆ ਕਿ ਪਰਿਵਾਰ ਨੇ ਕਦੇ ਖੂਹ ਨੂੰ ਬਚਾਉਣ ਦਾ ਵਾਅਦਾ ਕੀਤਾ ਸੀ। ਘਰ ਦੀ ਅਲਮਾਰੀ ਵਿੱਚ ਮਿਲੀ ਡਾਇਰੀ ਵਿੱਚ ਪਾਣੀ ਦੇ ਪੁਰਾਣੇ ਰਾਹ ਦਾ ਨਕਸ਼ਾ ਸੀ।"),
            ("ਬੰਦ ਰਾਹ", "ਸਿਮਰਨ ਅਤੇ ਉਸਦੇ ਦੋਸਤ ਜੱਸ ਨੇ ਖੇਤਾਂ ਵਿੱਚ ਨਕਸ਼ੇ ਵਾਲੀਆਂ ਨਿਸ਼ਾਨੀਆਂ ਲੱਭੀਆਂ। ਇੱਕ ਨਵੀਂ ਕੰਧ ਨੇ ਮੀਂਹ ਦਾ ਪਾਣੀ ਖੂਹ ਤੱਕ ਪਹੁੰਚਣ ਤੋਂ ਰੋਕਿਆ ਹੋਇਆ ਸੀ।"),
            ("ਮਿਲ ਕੇ ਖੁਦਾਈ", "ਪਿੰਡ ਦੇ ਲੋਕਾਂ ਨੇ ਨਾਲਾ ਸਾਫ਼ ਕੀਤਾ ਅਤੇ ਕੰਧ ਵਿੱਚ ਪਾਣੀ ਲਈ ਰਸਤਾ ਬਣਾਇਆ। ਪਹਿਲੀ ਬੂੰਦ ਡਿੱਗੀ ਤਾਂ ਖੂਹ ਵਿੱਚ ਤਾਰਿਆਂ ਦਾ ਅਕਸ ਮੁੜ ਚਮਕਿਆ।"),
            ("ਸਾਂਝਾ ਅਸਮਾਨ", "ਖੂਹ ਫਿਰ ਪਿੰਡ ਦਾ ਮਿਲਣ ਵਾਲਾ ਥਾਂ ਬਣ ਗਿਆ। ਸਿਮਰਨ ਨੇ ਡਾਇਰੀ ਦੀ ਕਹਾਣੀ ਬੱਚਿਆਂ ਨੂੰ ਸੁਣਾਈ, ਤੇ ਹਰ ਪਰਿਵਾਰ ਨੇ ਉਸਦੀ ਦੇਖਭਾਲ ਦੀ ਵਾਰੀ ਲਈ।"),
        ),
    },
    {
        "key": "gujarati-kite-post",
        "title": "પતંગની ટપાલ",
        "author": "મિતાલી પટેલ",
        "email": "seed-author-mitali-patel@wingsaga.test",
        "country": "India",
        "language": "Gujarati",
        "genre": "Romance",
        "secondary_genre": "Contemporary Fiction",
        "description": "છત પર અટવાયેલી પતંગો સાથે આવતા સંદેશાઓ બે પડોશીઓને જૂની ગેરસમજ દૂર કરવામાં મદદ કરે છે.",
        "cover": "paper-moons-lagos.jpg",
        "accent": "#E47A58",
        "tags": ("gujarati-fiction", "kites", "neighbours"),
        "chapters": (
            ("લાલ પતંગ", "કાવ્યાની છત પર લાલ પતંગ આવી અટકી. તેની દોરીમાં બાંધેલી ચિઠ્ઠી જૂના પડોશી નિખિલની હતી, જે વર્ષોથી તેની સાથે બોલ્યો નહોતો."),
            ("દોરીનો સંદેશ", "બંનેએ પતંગો દ્વારા નાની નાની વાતો લખવી શરૂ કરી. દરેક ચિઠ્ઠી સાથે એક અધૂરી યાદ પાછી આવતી, પણ કોઈએ જૂની ફરિયાદનો ઉલ્લેખ કર્યો નહીં."),
            ("પવનની દિશા", "કાવ્યાને ખબર પડી કે તેમના પરિવાર વચ્ચેનો ઝઘડો ખોટા સરનામે પહોંચેલા પત્રથી શરૂ થયો હતો. નિખિલે તેના પિતાની જૂની ફાઇલમાં સાચો પત્ર શોધ્યો."),
            ("એક જ આકાશ", "બંને પરિવારો છત પર મળ્યા અને પત્ર સૌએ વાંચ્યો. ગુસ્સાની જગ્યાએ હાસ્ય આવ્યું; વર્ષો જૂની ગેરસમજ એક સાંજે ઓગળી ગઈ."),
            ("નવી ઉડાન", "ઉત્સવના દિવસે કાવ્યા અને નિખિલે સાથે મોટી પતંગ ઉડાડી. આ વખતે કોઈ સંદેશ દોરીમાં બાંધેલો નહોતો—તેઓએ વાતો સીધી એકબીજાને કહી."),
        ),
    },
    {
        "key": "bhojpuri-mango-rain",
        "title": "आम के बगइचा में बरखा",
        "author": "दीपक यादव",
        "email": "seed-author-deepak-yadav@wingsaga.test",
        "country": "India",
        "language": "Bhojpuri",
        "genre": "Drama",
        "secondary_genre": "Family Fiction",
        "description": "गाँव के पुरनका आम के बगइचा के बचावे खातिर एगो परिवार अपना पुरान राज आ नयका सपना के सामना करेला।",
        "cover": "saltline-signal.jpg",
        "accent": "#2F6F73",
        "tags": ("bhojpuri-fiction", "village-life", "family"),
        "chapters": (
            ("पहिल बरखा", "रवि शहर से गाँव लौटले त आम के बगइचा सूखत रहे। दादी बतवली कि बरखा के पानी अब पुरनका नाला से बगइचा तक ना पहुँचत रहे।"),
            ("माटी के निशान", "रवि आ उनकर बहिन गुड़िया खेत में पुरान नक्सा खोजलें। नक्सा में पानी के राह ओह जमीन से जात रहे जहाँ अब नया दीवार बनल रहे।"),
            ("गाँव के बैठक", "कुछ लोग दीवार हटावे के खिलाफ रहलें, बाकिर किसान लोग पानी के पुरान हिसाब देखवलस। सबके समझ में आइल कि नाला बंद होखे से सभे के नुकसान भइल बा।"),
            ("मेहनत के दिन", "गाँव के लोग मिलके नाला साफ कइलें। पहिला तेज बरखा में पानी बगइचा तक पहुँचल आ सूखल पेड़न के जड़ फिर से भींज गइल।"),
            ("नया आम", "अगिला मौसम में पेड़ पर छोट-छोट आम लागल। रवि शहर लौटे से पहिले बगइचा के देखभाल खातिर गाँव के बच्चन के साथ एगो छोट समूह बनवलें।"),
        ),
    },
    {
        "key": "odia-sea-of-letters",
        "title": "ଚିଠିର ସମୁଦ୍ର",
        "author": "ସୁଭଦ୍ରା ଦାସ",
        "email": "seed-author-subhadra-das@wingsaga.test",
        "country": "India",
        "language": "Odia",
        "genre": "Mystery",
        "secondary_genre": "Coastal Fiction",
        "description": "ପୁରୁଣା ଡାକଘରରେ ମିଳିଥିବା ଚିଠିଗୁଡ଼ିକ ଉପକୂଳ ଗାଁର ଏକ ଭୁଲିଯାଇଥିବା କାହାଣୀକୁ ଖୋଲିଦିଏ।",
        "cover": "library-beneath-moon.jpg",
        "accent": "#78629B",
        "tags": ("odia-fiction", "coastal-mystery", "letters"),
        "chapters": (
            ("ପୁରୁଣା ଡାକଘର", "ନୀଳା ଝଡ଼ ପରେ ବନ୍ଦ ଡାକଘର ସଫା କରୁଥିଲା। କାଠର ମେଜ ତଳେ ନିଜ ଜେଜେମାଙ୍କ ନାମରେ ଲେଖା ଅନେକ ଚିଠି ମିଳିଲା।"),
            ("ଲୁଣିଆ କାଗଜ", "ଚିଠିରେ ସମୁଦ୍ର ପାଖରେ ଥିବା ଏକ ହାରାଇଯାଇଥିବା ବସତିର କଥା ଥିଲା। ଗାଁର ବୃଦ୍ଧ ମାଛଧରାଳି ସେହି ନାମଟିକୁ ଚିହ୍ନିଲେ।"),
            ("ବାଲି ତଳର ରାସ୍ତା", "ନୀଳା ଓ ତାଙ୍କ ସାଙ୍ଗ ଅମର ଜୁଆର ହଟିବା ପରେ ପୁରୁଣା ପଥ ଖୋଜିଲେ। ବାଲି ତଳେ ପଥରର ଚିହ୍ନ ଡାକଘରକୁ ଫେରି ଯାଉଥିଲା।"),
            ("ଫେରିଥିବା ଠିକଣା", "ଗାଁଲୋକେ ଚିଠିର ଠିକଣା ମିଳାଇଲେ ଏବଂ ହାରାଇଥିବା ପରିବାରର ବଂଶଧରଙ୍କୁ ଖୋଜିଲେ। ସେମାନେ ଘରକୁ ଫେରିବାକୁ ଚାହୁଁଥିଲେ।"),
            ("ଖୋଲା ଦ୍ୱାର", "ପରିବାରଟି ପୁରୁଣା ଘର ମରାମତି କଲା ଏବଂ ଡାକଘରକୁ ଛୋଟ ସଂଗ୍ରହାଳୟ କଲା। ନୀଳା ଶେଷ ଚିଠିଟି ସମସ୍ତଙ୍କ ସହିତ ପଢ଼ିଲା।"),
        ),
    },
    {
        "key": "sindhi-desert-well",
        "title": "ريگستان جو چشمو",
        "author": "سحر زهرا",
        "email": "seed-author-sahar-zahra@wingsaga.test",
        "country": "Pakistan",
        "language": "Sindhi",
        "genre": "Adventure",
        "secondary_genre": "Mystery",
        "description": "ريگستان ۾ هڪ پراڻو نقشو سحر کي اهڙي چشمي تائين وٺي وڃي ٿو جيڪو سڄي ڳوٺ جي ڪهاڻي بدلائي سگهي ٿو۔",
        "cover": "glass-mapmaker.jpg",
        "accent": "#47718E",
        "tags": ("sindhi-fiction", "desert-adventure", "water"),
        "chapters": (
            ("مٽيءَ جو نقشو", "سحر کي ڏاڏي جي صندوق مان ريگستان جو هڪ نقشو مليو. ان تي هڪ چشمي جي نشاني هئي، جنهن جو نالو ڳوٺ ۾ ڪنهن کي ياد نه هو۔"),
            ("اُٺن جا پير", "هوءَ پنهنجي دوست اياز سان گڏ پراڻي قافلي واري رستي تي نڪتي. واريءَ هيٺان پٿر جا نشان کين هڪ سڪل کوهه تائين وٺي ويا۔"),
            ("لڪل پاڻي", "کوهه جي ڀت ۾ هڪ بند ٿيل رستو هو. ڳوٺ جي وڏي ٻڌايو ته پراڻي ٻوڏ کان پوءِ ماڻهو پاڻيءَ جو رستو مٽائي ويٺا هئا۔"),
            ("سڀني جي محنت", "ڳوٺاڻن گڏجي رستو صاف ڪيو ۽ کوهه جي ڀرسان نئين نالي ٺاهي. پهرين پاڻي نڪرڻ تي ٻارن جا آواز سڄي ماٿريءَ ۾ گونجڻ لڳا۔"),
            ("نئين اميد", "چشمي جو پاڻي هر گهر تائين پهتو. سحر نقشو ڳوٺ جي اسڪول ۾ رکيو ته جيئن ايندڙ نسل پاڻي ۽ پنهنجي تاريخ ٻنهي جي حفاظت ڪري۔"),
        ),
    },
    {
        "key": "nepali-hill-bell",
        "title": "पहाडको हराएको घण्टी",
        "author": "अनिशा गुरुङ",
        "email": "seed-author-anisha-gurung@wingsaga.test",
        "country": "Nepal",
        "language": "Nepali",
        "genre": "Adventure",
        "secondary_genre": "Family Drama",
        "description": "पहिरोपछि हराएको गाउँको घण्टी खोज्दा अनिशाले पुरानो गोरेटो र गाउँलेहरूको साझा इतिहास भेट्छिन्।",
        "cover": "red-comets-sleep.jpg",
        "accent": "#684B7F",
        "tags": ("nepali-fiction", "mountain-village", "adventure"),
        "chapters": (
            ("पहिरोको बिहान", "पहिरोले गाउँको चौतारो पुरेपछि घण्टी हरायो। अनिशाले ढुंगामुनि आफ्नो हजुरबुबाले बनाएको पुरानो बाटोको नक्सा भेटिन्।"),
            ("जंगलको गोरेटो", "उनी र साथी पासाङ नक्सा बोकेर जंगलतिर लागे। बाटोमा भेटिएका ढुंगाका चिन्हले उनीहरूलाई खोलाको माथिल्लो किनारसम्म पुर्‍याए।"),
            ("घण्टीको आवाज", "हावाले एउटा पुरानो गुम्बाबाट हल्का आवाज ल्यायो। भित्र घण्टी सुरक्षित थियो, तर गाउँ फर्कने पुल बाढीले भत्किएको थियो।"),
            ("हातेमालो", "गाउँलेहरूले मिलेर अस्थायी पुल बनाए र घण्टीलाई सावधानीपूर्वक तल ल्याए। प्रत्येक परिवारले बाटो सफा गर्न आफ्नो समय र औजार दियो।"),
            ("नयाँ चौतारो", "घण्टी फेरि बज्दा सबै गाउँले चौतारोमा भेला भए। अनिशाले नक्सा विद्यालयलाई दिइन्, ताकि पुराना बाटाहरू कसैले नबिर्सियोस्।"),
        ),
    },
    {
        "key": "magahi-moon-well",
        "title": "चाँदनी वाला कुआँ",
        "author": "मनीषा कुमारी",
        "email": "seed-author-manisha-kumari@wingsaga.test",
        "country": "India",
        "language": "Magahi",
        "genre": "Fantasy",
        "secondary_genre": "Village Fiction",
        "description": "गाँव के चाँदनी वाला कुआँ के पानी में पुरनका कहानी चमके ला, आ एक लड़की ओकर असली मतलब खोजे ला।",
        "cover": "ember-street-radio.jpg",
        "accent": "#C45E37",
        "tags": ("magahi-fiction", "village-magic", "water"),
        "chapters": (
            ("चमकत पानी", "रानी रात में पुरनका कुआँ पर गेली त पानी में चाँद के संगे एगो अंजान घर के परछाईं देखली। भोर होते-होते ऊ परछाईं गायब हो गेल।"),
            ("दादी के बात", "दादी बतइलथिन कि कुआँ गाँव के पहिलका बस्ती के राह देखावऽ हल। रानी के हाथ एगो पुरनका पन्ना लागल जेकरा पर खेत आ पोखर के नक्सा बनल हल।"),
            ("माटी के नीचे", "रानी आ ओकर संगी दीपक नक्सा के निशान खोजे लगलथिन। पोखर के पानी एगो बंद नाली से मुड़ के दूर जा रहल हल।"),
            ("राह खोलल", "गाँव के लोग मिलके नाली साफ कइलक। पानी फेर पोखर में आइल आ कुआँ के किनारे सूखल पीपर में नयका पात निकलल।"),
            ("सबके कहानी", "रानी नक्सा स्कूल में रख देलक आ दादी से पुरनका बस्ती के किस्सा लिखवइलक। अब बच्चा लोग हर चाँदनी रात कुआँ लगे कहानी सुने ला।"),
        ),
    },
)

SEED_STORIES = tuple(
    {
        **story,
        "cover": f"recommendation-{story['key']}.jpg",
    }
    for story in (*SEED_STORIES, *build_multilingual_seed_stories())
)


def _row_value(row: Any, key: str, index: int = 0) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    try:
        return row[index]
    except (IndexError, KeyError, TypeError):
        return None


def _ensure_registry(execute_write: Callable[..., Any], use_sqlite: bool) -> None:
    if use_sqlite:
        execute_write(
            """
            CREATE TABLE IF NOT EXISTS recommendation_seed_registry (
                seed_key TEXT PRIMARY KEY,
                book_id INTEGER NOT NULL UNIQUE,
                FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
            )
            """,
            (),
        )
        return
    execute_write(
        """
        CREATE TABLE IF NOT EXISTS recommendation_seed_registry (
            seed_key VARCHAR(100) PRIMARY KEY,
            book_id INT NOT NULL UNIQUE,
            CONSTRAINT fk_recommendation_seed_book
                FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
        )
        """,
        (),
    )


def seed_recommendation_catalog(
    fetch_all: Callable[..., Any],
    execute_write: Callable[..., Any],
    *,
    use_sqlite: bool = False,
) -> dict[str, int]:
    """Create missing sample authors, stories, chapters, and tag links in batches."""
    _ensure_registry(execute_write, use_sqlite)
    report = {
        "stories_added": 0,
        "authors_added": 0,
        "chapters_added": 0,
        "tag_links_added": 0,
        "covers_updated": 0,
    }
    if not SEED_STORIES:
        return report

    def placeholders(count: int) -> str:
        return ", ".join(["%s"] * count)

    def insert_many(
        table: str,
        columns: tuple[str, ...],
        rows: list[tuple[Any, ...]],
    ) -> int:
        if not rows:
            return 0
        column_sql = ", ".join(columns)
        row_sql = "(" + ", ".join(["%s"] * len(columns)) + ")"
        affected_total = 0
        for offset in range(0, len(rows), 100):
            batch = rows[offset:offset + 100]
            values_sql = ", ".join([row_sql] * len(batch))
            params = tuple(value for row in batch for value in row)
            _, affected = execute_write(
                f"INSERT OR IGNORE INTO {table} ({column_sql}) VALUES {values_sql}",
                params,
            )
            affected_total += max(0, int(affected or 0))
        return affected_total

    emails = [str(story["email"]) for story in SEED_STORIES]
    insert_authors = [
        (email, "seed", story["author"], story["country"])
        for email, story in zip(emails, SEED_STORIES)
    ]
    report["authors_added"] = insert_many(
        "app_users", ("email", "provider", "display_name", "country"), insert_authors
    )
    author_rows = fetch_all(
        f"SELECT id, email FROM app_users WHERE email IN ({placeholders(len(emails))})",
        tuple(emails),
    ) or []
    author_ids = {
        str(_row_value(row, "email", 1)): int(_row_value(row, "id") or 0)
        for row in author_rows
    }
    missing_authors = [email for email in emails if not author_ids.get(email)]
    if missing_authors:
        raise RuntimeError(f"Could not resolve seeded author accounts: {missing_authors[:3]}")

    keys = [str(story["key"]) for story in SEED_STORIES]
    registered_rows = fetch_all(
        f"SELECT seed_key, book_id FROM recommendation_seed_registry WHERE seed_key IN ({placeholders(len(keys))})",
        tuple(keys),
    ) or []
    book_ids = {
        str(_row_value(row, "seed_key")): int(_row_value(row, "book_id") or 0)
        for row in registered_rows
    }

    titles = [str(story["title"]) for story in SEED_STORIES]
    existing_rows = fetch_all(
        f"SELECT id, title, author, user_id FROM books WHERE title IN ({placeholders(len(titles))})",
        tuple(titles),
    ) or []
    existing_books = {
        (int(_row_value(row, "user_id", 3) or 0), str(_row_value(row, "title", 1)), str(_row_value(row, "author", 2))):
        int(_row_value(row, "id") or 0)
        for row in existing_rows
    }
    for story in SEED_STORIES:
        key = str(story["key"])
        if book_ids.get(key):
            continue
        author_id = author_ids[str(story["email"])]
        matched_id = existing_books.get((author_id, str(story["title"]), str(story["author"])))
        if matched_id:
            book_ids[key] = matched_id

    missing_books = [
        story for story in SEED_STORIES if not book_ids.get(str(story["key"]))
    ]
    book_rows = []
    for story in missing_books:
        completed = bool(story.get("is_completed", False))
        book_rows.append((
            author_ids[str(story["email"])],
            story["title"],
            story["author"],
            story["description"],
            f"story_card_images/recommendation_seeds/{story['cover']}",
            story["accent"],
            "recently_completed" if completed else "recently_updated",
            str(story.get("status_text") or ("Completed" if completed else "Ongoing")),
            0,
            story["genre"],
            story["genre"],
            story["secondary_genre"],
            1 if completed else 0,
            "Read now",
            0,
            str(story.get("content_warnings") or ""),
            str(story.get("audience") or "All Ages"),
            story["language"],
        ))
    report["stories_added"] = insert_many(
        "books",
        (
            "user_id", "title", "author", "description", "cover_path", "accent_hex",
            "section_name", "status_text", "rating", "genre", "primary_genre",
            "secondary_genre", "is_completed", "cta_label", "sort_order",
            "content_warnings", "audience", "language",
        ),
        book_rows,
    )

    existing_rows = fetch_all(
        f"SELECT id, title, author, user_id FROM books WHERE title IN ({placeholders(len(titles))})",
        tuple(titles),
    ) or []
    existing_books = {
        (int(_row_value(row, "user_id", 3) or 0), str(_row_value(row, "title", 1)), str(_row_value(row, "author", 2))):
        int(_row_value(row, "id") or 0)
        for row in existing_rows
    }
    for story in SEED_STORIES:
        key = str(story["key"])
        if not book_ids.get(key):
            book_ids[key] = existing_books.get((
                author_ids[str(story["email"])],
                str(story["title"]),
                str(story["author"]),
            ), 0)
        if not book_ids[key]:
            raise RuntimeError(f"Could not resolve seeded story {key}")

    insert_many(
        "recommendation_seed_registry",
        ("seed_key", "book_id"),
        [(str(story["key"]), book_ids[str(story["key"])]) for story in SEED_STORIES],
    )

    cover_rows = [
        (
            book_ids[str(story["key"])],
            f"story_card_images/recommendation_seeds/{story['cover']}",
        )
        for story in SEED_STORIES
    ]
    cover_case = " ".join("WHEN %s THEN %s" for _ in cover_rows)
    cover_ids = placeholders(len(cover_rows))
    _, report["covers_updated"] = execute_write(
        f"""
        UPDATE books
        SET cover_path = CASE id {cover_case} ELSE cover_path END
        WHERE id IN ({cover_ids})
          AND COALESCE(cover_path, '') <> CASE id {cover_case} ELSE cover_path END
        """,
        tuple(value for row in cover_rows for value in row)
        + tuple(book_id for book_id, _cover_path in cover_rows)
        + tuple(value for row in cover_rows for value in row),
    )
    report["covers_updated"] = max(0, int(report["covers_updated"] or 0))

    all_book_ids = list(dict.fromkeys(book_ids[str(story["key"])] for story in SEED_STORIES))
    chapter_rows = fetch_all(
        f"SELECT story_id, chapter_number FROM chapters WHERE story_id IN ({placeholders(len(all_book_ids))})",
        tuple(all_book_ids),
    ) or []
    existing_chapters = {
        (int(_row_value(row, "story_id") or 0), int(_row_value(row, "chapter_number", 1) or 0))
        for row in chapter_rows
    }
    missing_chapters = []
    for story in SEED_STORIES:
        book_id = book_ids[str(story["key"])]
        for chapter_number, (chapter_title, content) in enumerate(story["chapters"], start=1):
            if (book_id, chapter_number) not in existing_chapters:
                missing_chapters.append((
                    book_id, chapter_number, chapter_title, content, chapter_number,
                ))
    report["chapters_added"] = insert_many(
        "chapters",
        ("story_id", "chapter_number", "title", "content", "sort_order", "submission_status"),
        [(*row, "published") for row in missing_chapters],
    )

    tag_names = sorted({
        str(tag).strip()
        for story in SEED_STORIES
        for tag in story["tags"]
        if str(tag).strip()
    })
    insert_many("tags", ("name",), [(name,) for name in tag_names])
    tag_rows = fetch_all(
        f"SELECT id, name FROM tags WHERE name IN ({placeholders(len(tag_names))})",
        tuple(tag_names),
    ) or []
    tag_ids = {
        str(_row_value(row, "name", 1)).casefold(): int(_row_value(row, "id") or 0)
        for row in tag_rows
    }
    missing_tags = [name for name in tag_names if not tag_ids.get(name.casefold())]
    if missing_tags:
        raise RuntimeError(f"Could not resolve recommendation tags: {missing_tags[:3]}")

    link_rows = [
        (book_ids[str(story["key"])], tag_ids[str(tag).strip().casefold()])
        for story in SEED_STORIES
        for tag in story["tags"]
        if str(tag).strip()
    ]
    existing_links = fetch_all(
        f"SELECT book_id, tag_id FROM book_tags WHERE book_id IN ({placeholders(len(all_book_ids))})",
        tuple(all_book_ids),
    ) or []
    existing_link_ids = {
        (int(_row_value(row, "book_id") or 0), int(_row_value(row, "tag_id", 1) or 0))
        for row in existing_links
    }
    missing_links = [link for link in link_rows if link not in existing_link_ids]
    report["tag_links_added"] = insert_many(
        "book_tags", ("book_id", "tag_id"), missing_links
    )

    LOGGER.info("%s: %s", SEED_VERSION, report)
    return report
