from jobradar.text import slug


def test_slug_is_a_safe_unique_file_name():
    assert slug("workday-acme.wd5.myworkdayjobs.com/Careers") == "workday-acme-wd5-myworkdayjobs-com-careers"
    ticked = slug("workday-acme.wd5.myworkdayjobs.com/Careers?q=devops")
    assert ticked != slug("workday-acme.wd5.myworkdayjobs.com/Careers?q=sre")
    assert len(slug("x" * 300)) <= 70
