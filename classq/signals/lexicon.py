"""Small built-in word lists and cue patterns (no external downloads)."""

from __future__ import annotations

import re

# Tokens in speaker labels that are device/account names rather than personal names.
DEVICE_TOKENS: frozenset[str] = frozenset(
    """iphone ipad ipod android galaxy samsung redmi xiaomi oppo vivo realme oneplus pixel
    nokia motorola moto lenovo dell hp asus acer macbook mac laptop desktop pc tablet tab
    phone mobile user guest admin zoom owner host device home office mps gmail com""".split()
)

# Common English / classroom / chess words. Used (a) to stop fuzzy name matching from
# swallowing ordinary words and (b) as a rough vocabulary for coherence scoring.
COMMON_WORDS: frozenset[str] = frozenset(
    """a about above after again against all almost alone along already also always am an and
    another answer any anyone anything are area around as ask asked at attack away back bad
    be because become been before begin being below best better between big black block board
    both bring but by call called came can cannot capture captured castle castling center
    centre check checkmate chess class clear close come comes could count cover dark day
    defend defended did different do does doing done don't down draw each early easy either
    else end enough even evening ever every everyone everything example exactly excellent eye
    fact far fast few file final find fine first five follow for forward four free friend
    friends from front full game games gave get give given go goes going gone good got great
    had half hand happen happened happy hard has have he hear heard hello help her here hey hi
    high him his hold home how however i i'm idea if important in inside instead into is it
    it's its join just keep kind king knight know last later learn learned learnt least left
    less lesson let let's level life light like line little long look looking lose lost lot
    made make many mate may me mean means middle might mind mine minute minutes miss more
    morning most move moved moves much must my name need never new next nice night no none
    not nothing now number of off ok okay old on once one only open opening or other our out
    over own pawn pawns people perfect piece pieces place play played player playing please
    point position possible practice previous problem put puzzle puzzles queen question
    questions quick quickly rank ready really remember right rook round rule rules said same
    saw say screen second see seen share should show side simple since sir small so some
    someone something sorry square squares start started stay still stop sure take taken
    talk teach tell than thank thanks that that's the their them then there these they thing
    things think third this those though three through time to today together told too took
    top try turn two under understand understood until up us use very wait want was watch
    way we we'll well went were what what's when where which while white who whole why will
    win with without won word work would wrong yeah yes yet you you're your yours zero
    bishop rook opponent tactic tactics fork pin skewer endgame middlegame notation diagonal
    good-bye goodbye bye homework video mute unmute audio camera network internet visible
    ma'am mam teacher coach student students madam okay. alright hmm uh um oh ah wow yay
    great awesome brilliant superb fantastic correct incorrect absolutely also anybody
    yep yup yes nope oops maybe beautiful lovely wonderful indeed whoa mmhm hmm jeez goodness
    true false negative positive seems soon listen alrighty completed finished finally easily
    normally interesting cool awful except takes sweet focus basics change smart copy quality
    exactly definitely sure fine done really seriously obviously perhaps probably nothing
    everything nobody whatever amen damn duh sneeze slide push shop party history created
    mornings overtime hospital agent detective metal whistle""".split()
)

# Capitalised words that are not names (sentence starters, chess terms, platforms...).
NON_NAME_CAPS: frozenset[str] = frozenset(
    w.casefold()
    for w in """I I'm I'll I've I'd OK Okay Ok Yes No Yeah Hi Hello Hey Good Very So Now Then
    And But Or If When What Why How Who Where Which This That These Those There Here It
    Its It's Let Let's Please Thank Thanks Sorry Sir Ma'am Mam Madam Miss Teacher Coach
    Today Tomorrow Yesterday Monday Tuesday Wednesday Thursday Friday Saturday Sunday
    January February March April May June July August September October November December
    King Queen Rook Bishop Knight Pawn Pawns Kings Queens Rooks Bishops Knights Castle
    Check Checkmate Stalemate White Black Chess Zoom Google Lichess Chesscom Chess.com
    English Malayalam Hindi Tamil India Indian Kerala Mr Mrs Ms Dr Great Excellent Nice
    Well Done All Everyone Anyone Can Could Do Did Does Is Are Was Were Will Would Should
    You Your We Our They He She His Her Him Them My Me Us One Two Three Four Five Six
    Seven Eight Nine Ten First Second Third Fourth Fifth Last Next Also Just Only Even
    Because Since After Before While Again Still Already Bye Goodbye Welcome Wow Oh Ah
    Hmm Uh Um Alright Right Wait Look See Come Go Take Give Tell Show Try Move Play
    Huh Mmm Hmmm God Otherwise Actually Remove Likewise Nope Pardon Guys Everybody Everyone
    Meanwhile Clearly Amazingly Suppose Namaste Yum Bro Aye Mom Dad Mummy Papa
    Italian Spanish Sicilian French English Russian Scandinavian Caro Kann London Ruy Lopez
    Opposition Defense Defence Defender Gambit Opening Endgame Middlegame Zugzwang Desperado
    Arabian Royal Dragon Grandmaster Master Accelerated Hyper Rush Racer Fried Liver
    Academy Team Demo Weekly Special Super Fun Green Blue Pink Red Yellow Orange Purple
    Cross Eat Sad State Vision Czech Puzzle Puzzles Homework Video""".split()
)

HOMEWORK_RE = re.compile(
    r"\b(home\s?work|hw|assignment|worksheet|practi[cs]e at home|"
    r"puzzles? (?:for|before|till|until) (?:the )?next (?:class|session)|"
    r"(?:solve|do|complete|try) (?:these|those|the|this) .{0,30}?(?:at home|before next|for next)|"
    r"don'?t forget to (?:do|solve|practi[cs]e|complete|finish|try))\b",
    re.I,
)

# --- closing elements (applied to tutor speech in the final ~10 min only) ---------------
CLOSING_RECAP_RE = re.compile(
    r"\b(what did we (?:learn|do|discuss|see)|what have we learn(?:ed|t)|"
    r"(?:so )?today we (?:have )?(?:learn(?:ed|t)|discussed|saw|studied|covered|did)|"
    r"in today'?s (?:class|session) we|recap|summar(?:y|ise|ize)|"
    r"let me (?:just )?(?:revise|repeat)|(?:revise|repeat) it again|quick revision|to revise what)\b",
    re.I,
)
# "see you next week" / "meet next class" are goodbyes, not previews: removed before preview test
SEE_YOU_NEXT_RE = re.compile(
    r"\b(?:see|meet) (?:you )?(?:all |guys |everyone )?(?:in |on |at )?(?:the )?(?:next|coming) "
    r"(?:class|session|week|time|lesson)\b",
    re.I,
)
NEXT_SESSION_RE = re.compile(r"\b(?:next|coming|upcoming) (?:class|session|week|time|lesson)\b", re.I)
PREVIEW_CONTENT_RE = re.compile(
    r"\b(we will|we'll|we are going to|we're going to|we can|will be|learn|learning|doing|cover|topic|"
    r"quiz(?:zes)?|puzzles?|revise|discuss(?:ion)?|answer|meeting|tournament|start)\b",
    re.I,
)
GOODBYE_WORD_RE = re.compile(
    r"\b(bye|goodbye|good night|see you|take care|have a (?:good|nice|great) (?:day|evening|night|weekend))\b",
    re.I,
)
GROUP_RE = re.compile(r"\b(everyone|every one|everybody|all|guys|kids|children|friends|students)\b", re.I)
WRAP_UP_RE = re.compile(
    r"\b(that'?s (?:it|all) for today|end (?:today'?s|the|this|our) (?:class|session)|"
    r"wind up|ending (?:the|this|today'?s) (?:class|session))\b",
    re.I,
)

# --- personal / rapport questions (tutor, first 10 min) ---------------------------------
PERSONAL_RE = re.compile(
    r"\b(how (?:are|was|were|is|did) (?:you|your)|how'?s (?:your|you)|how are things|your day|"
    r"school|hobb(?:y|ies)|holidays?|vacation|how old|your age|birthday|what did you do|weekend|"
    r"favou?rite|where were you|did you (?:eat|have|go|enjoy|watch|visit)|lunch|dinner|breakfast|"
    r"food|exams?|festival|which (?:class|grade|standard)|what (?:class|grade|standard)|"
    r"where (?:are you|do you live)|family|brother|sister|mother|father|parents|"
    r"introduce (?:yourself|yourselves)|about yourself|feeling|tired|sick|fever|excited|enjoy(?:ing)?|"
    r"trip|travel|summer|weather|pets?|movie|sports?|cricket|football|mother tongue)\b",
    re.I,
)
# homework/book checks and "what's your name?" (roll-call/AV confusion) are not rapport
PERSONAL_EXCLUDE_RE = re.compile(r"\b(home\s?work|book|your name|name again)\b", re.I)
CHESS_RE = re.compile(
    r"\b(king|queen|rook|bishop|knight|pawn|moves?|squares?|check(?:mate)?|mate|board|pieces?|"
    r"position|opening|puzzles?|castl\w*|capture|attack|defend|rank|file|diagonal)\b",
    re.I,
)

# spoken/typed batch codes such as "B504" identify a class group: always redacted
BATCH_CODE_RE = re.compile(r"\bB[\s-]?\d{3,4}\b", re.I)
GREETING_RE = re.compile(
    r"\b(good (?:morning|afternoon|evening)|hello|hi|hey|welcome|how are you|how was your|"
    r"how's your|how is your)\b",
    re.I,
)
SELF_INTRO_RE = re.compile(
    r"\b(introduce (?:yourself|yourselves)|my name is|tell (?:me|us) (?:your name|about yourself)|"
    r"i am your (?:new )?(?:coach|teacher|trainer|tutor)|i'm your (?:new )?(?:coach|teacher|trainer|tutor)|"
    r"which (?:class|grade|school))\b",
    re.I,
)
RECAP_GOODBYE_RE = re.compile(
    r"\b(today we (?:learn(?:ed|t)|discussed|saw|studied|covered)|what did we learn|recap|"
    r"summar(?:y|ise|ize)|bye|goodbye|good night|see you|take care|next class|"
    r"that's all for today|end the class)\b",
    re.I,
)
UNDERSTANDING_RE = re.compile(
    r"\b(did you understand|do you understand|understood|is it clear|is that clear|clear\?|"
    r"any doubts?|any questions?|got it|does (?:it|that) make sense|are you following|"
    r"can you tell me why|why\?)",
    re.I,
)
PRAISE_RE = re.compile(
    r"\b(very good|excellent|well done|great job|good job|great|awesome|brilliant|superb|"
    r"fantastic|perfect|amazing|nice|good work|wonderful|correct)\b",
    re.I,
)
AV_ISSUE_RE = re.compile(
    r"\b(can you hear me|can't hear|cannot hear|not able to hear|unable to hear|"
    r"(?:you're|you are|you're still) on mute|on mute|network|internet|connection|"
    r"not visible|can't see|cannot see|can you see my screen|is my screen visible|"
    r"voice (?:is )?breaking|breaking up|lagging|lag|frozen|echo|no sound|"
    r"(?:your|my) (?:audio|video|camera|mic|microphone))\b",
    re.I,
)
