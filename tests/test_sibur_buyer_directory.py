from scripts.research.build_sibur_buyer_directory import contacts

def test_published_contact_corporate_only():
    c=['']*13;c[8:11]=['Иванов Иван Иванович','+7 (495) 777-55-00 доб. 1234','buyer@stg.sibur.ru']
    assert contacts(c)=={'name_as_published':'Иванов Иван Иванович','email':'buyer@stg.sibur.ru','phone':'+7 (495) 777-55-00 доб. 1234'}
    c[9]='+7 (999) 123-45-67';assert contacts(c)['phone'] is None
    c[10]='private@example.com';assert contacts(c) is None
