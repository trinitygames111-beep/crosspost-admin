from app import captions


def test_parse_hashtags_normalises_and_dedupes():
    assert captions.parse_hashtags("#AR, gaming  #ar #fun!  ##x") == ["#AR", "#gaming", "#fun", "#x"]
    assert captions.parse_hashtags("") == []


def test_youtube_title_first_line_with_shorts_and_limit():
    assert captions.youtube_title("\nHello <world>\nmore") == "Hello world #Shorts"
    long = captions.youtube_title("x" * 200)
    assert len(long) <= 100 and long.endswith("… #Shorts")


def test_youtube_description_adds_shorts_once():
    assert captions.youtube_description("Hi", ["#a"]) == "Hi\n\n#a #Shorts"
    assert captions.youtube_description("Hi", ["#shorts"]).count("#") == 1


def test_instagram_caption_drops_shorts_and_caps_tags():
    tags = ["#Shorts"] + [f"#t{i}" for i in range(40)]
    cap = captions.instagram_caption("Hi", tags)
    assert "#Shorts" not in cap and cap.count("#") == 30


def test_validate():
    assert captions.validate("", []) == ["Caption is empty."]
    assert captions.validate("ok", [f"#t{i}" for i in range(31)])
    assert captions.validate("x" * 2300, [])
    assert captions.validate("fine", ["#a"]) == []
