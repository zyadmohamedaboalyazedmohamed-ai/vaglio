import sys; import os
sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
src = open(os.path.join(sys.path[0], "selftest.py"), encoding="utf-8").read()
SAMPLES = {}
exec(src[src.index("SAMPLES = {"):src.index("# question -> expected")])
SUMMARY = "Due to graduate in 2016, I have acquired technical knowledge and skills from my course as well as practical and business skills from my industrial year in a software company in the Netherlands."
CVS = dict(SAMPLES)
CVS["amelia_cv2.md"] = f"""# Curriculum vitae
{SUMMARY}
## PERSONAL DETAILS
<table><tr><td>Name</td><td>Amelia Davis</td></tr><tr><td>Address</td><td>14 Tottenham Court Road, London, W1T 1JY</td></tr>
<tr><td>Phone number</td><td>+44 20 7946 0638</td></tr><tr><td>Email address</td><td>amelia.davis@example.co.uk</td></tr></table>
## WORK EXPERIENCE
2015 - present Junior software developer
Explore the web ltd, London
## EDUCATION AND QUALIFICATIONS
2012 - 2014 Computer Science and Software Engineering
University of London
BSc Computer Science and So4ware Engineering with industrial year.
2012 - 2014 BTEC Level 3 ICT and A-level maths
Highbridge College"""
CVS["amelia_cv.md"] = f"""## AMELIA DAVIS
PERSONAL DETAILS
Name
Amelia Davis
Address
14 Tottenham Court Road,
London, W1T1JY
Phone number
+44 20 7946 0638
## EDUCATION AND QUALIFICATIONS
Computer Science and Software Engineering sep 2002 - jun 2007
University of London
BTEC Level 3 ICT and A-level maths sep 1998 - jun 2002
Highbridge College"""
CVS["giulia_bianchi.md"] = """CURRICULUM VITAE
INFORMAZIONI PERSONALI
<table><tr><td>Nome</td><td>Giulia Bianchi</td></tr>
<tr><td>Indirizzo</td><td>Via Roma 10, 33100 Udine (UD)</td></tr>
<tr><td>Telefono</td><td>+39 333 123 4567</td></tr></table>
ESPERIENZA LAVORATIVA
2018 - oggi | Sviluppatrice software | Danieli S.p.A., Buttrio
2015 - 2018 | Stage | Microsoft Italia, Milano
ISTRUZIONE E FORMAZIONE
2012 - 2015 | Laurea Magistrale in Ingegneria Informatica | Università di Padova
2007 - 2012 | Diploma di maturità scientifica | Liceo Marinelli, Udine
DISPONIBILITÀ
Tempo pieno, tempo indeterminato. Disponibile anche allo smart working."""
CVS["marco_neri.md"] = """Marco Neri
Residente a Pordenone · marco.neri@example.it · 347 111 2233
Obiettivo: cerco uno stage o un tirocinio curriculare nel marketing digitale.
FORMAZIONE
Laureando in Economia, Università di Trieste
Diploma di maturità linguistica, Liceo Leopardi (2021)
COMPETENZE
Scrum Master certificato, Excel"""
CVS["luca_ferri.md"] = """LUCA FERRI
Viale Monza 120, 20127 Milano (MI) | luca.ferri@example.it
Esperienza
2019 - 2024 Project Manager, Accenture S.p.A., Roma
Istruzione
Dottorato di ricerca in Fisica - Università La Sapienza, Roma
Disponibilità: partita IVA o part-time"""
CVS["anna_rossi.md"] = """Anna Rossi
Email: anna@example.it
Esperienze: 2016 - 2020 Commessa part-time presso Coop, Udine
Istruzione: Diploma di ragioneria, Istituto Tecnico Zanon"""
