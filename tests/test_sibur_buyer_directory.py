from scripts.research.build_sibur_buyer_directory import contacts

def test_published_contact_corporate_only():
    c=['']*13;c[8:11]=['Иванов Иван Иванович','+7 (495) 777-55-00 доб. 1234','buyer@stg.sibur.ru']
    assert contacts(c)=={'name_as_published':'Иванов Иван Иванович','email':'buyer@stg.sibur.ru','phone':'+7 (495) 777-55-00 доб. 1234'}
    c[9]='+7 (999) 123-45-67';assert contacts(c)['phone'] is None
    c[10]='private@example.com';assert contacts(c) is None


def test_non_sibur_corporate_domains_bound_to_organizer():
    c=['']*13;c[6]='ООО "АМУРСКИЙ ГХК"';c[8:11]=['Иванов Иван Иванович','+7 (416) 433-51-51 доб. 1803','buyer@amur-gcc.ru']
    assert contacts(c)['email']=='buyer@amur-gcc.ru'
    c[6]='ООО "Другая компания"';assert contacts(c) is None
    c[6]='ООО "Новые ресурсы"';c[10]='buyer@newresources.ru';assert contacts(c)['email']=='buyer@newresources.ru'
