# Database quality

Made by `python scripts/report_quality.py`. "Official" means: we hold a link to the official page and its exact wording.

## Programs

125 programs are stored: the 117 of the first catalogue and 8 added from official pages. **77 are confirmed and shown.** The others stay in the database but are not searched, ranked or recommended.

| Result of the check | Programs | Meaning |
|---|---|---|
| active | 77 | Confirmed on an official page. |
| unresolved | 31 | We could not confirm this program on an official page. |
| wrong_level | 9 | This record is not a master's program of its own. |
| closed | 6 | This program takes no new students. |
| duplicate | 2 | This record is a duplicate of another program. |

## Fields of the 77 active programs

| Field | Official value | Share | Otherwise |
|---|---|---|---|
| Tuition or "no tuition" | 48 of 77 | 62% | shown as "Not verified" and left out of budget filters |
| Deadline | 30 of 77 | 39% | shown as not verified; the older date is not used |
| Any admission requirement | 57 of 77 | 74% | the reason is shown, see below |
| Complete requirement list | 32 of 77 | 42% | never reported as "eligible" |
| Academic rule | 52 of 77 | 68% |  |
| Language rule | 47 of 77 | 61% |  |
| Document list | 37 of 77 | 48% |  |
| Language of teaching (older catalogue) | 77 of 77 | 100% | not re-checked for every program |
| Duration (older catalogue) | 65 of 77 | 84% | not re-checked for every program |

### Why requirements are incomplete

| State | Active programs | Meaning |
|---|---|---|
| verified | 32 | The list on the official page was read completely. |
| partial | 25 | The official page we read lists only some of the requirements. |
| inaccessible | 10 | The official page refuses automatic reading or did not open. |
| extraction_failed | 7 | We could not read the requirements on the official page. |
| not_published | 3 | The official page we read does not state the requirements. |

## Scholarships

22 scholarships are stored. 19 have a link and wording for coverage and dates; 3 older RWTH records keep the text of their official regulations. 0 are confirmed by a person.

| Application state | Scholarships |
|---|---|
| see_source | 7 |
| dated | 7 |
| upcoming | 4 |
| closed | 3 |
| rolling | 1 |

## Decisions made without asking for each one

No stored value of the first catalogue was overwritten or deleted. These records are hidden:

| ID | Program | University | Decision | Reason |
|---|---|---|---|---|
| 2 | Graduate School: Aachen Institute for Advanced Study in Computational Engineering Science (AICES) | RWTH Aachen University | unresolved | AICES is named as a graduate school, and we could not confirm that it is a master's degree. |
| 8 | Computer and Communications Technology | Saarland University | unresolved | We found no current official page for this program. |
| 11 | Medical Engineering — Medical Image and Data Processing | Friedrich-Alexander University Erlangen-Nuremberg | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 12 | Informatics | Technical University of Munich | duplicate of 4 | TUM offers one Informatics master's program. Program 4 is the same degree. |
| 14 | Internet Technologies and Information Systems (ITIS) | Leibniz University Hannover | unresolved | ITIS was a joint program of several universities. TU Clausthal lists it as discontinued, and we found no current page in Hannover. |
| 16 | Social and Economic Data Analysis (SEDA) | University of Konstanz | unresolved | The university's robots rules forbid automatic reading, so we could not confirm the program. |
| 22 | Management (Information Systems Management) | Walden University | wrong_level | The official page for this name is a PhD specialization, not a master's program. |
| 23 | Information Technology Management | Webster University | unresolved | The program's catalog page is gone, so we could not confirm that it still exists. The rules shown are the general rules of the university. |
| 25 | Computer and Systems Engineering | Rensselaer Polytechnic Institute | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 28 | Master of Science in Information Systems Management | Walden University | closed | The university takes no new students for this program. |
| 29 | Computer Science | University of California | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 34 | Computer Science | Princeton University | closed | The department takes no master's applications for fall 2027. |
| 35 | Spatial Informatics | University of Southern California | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 37 | Health Information Systems | University of Pittsburgh | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 38 | Computer Science | The Pennsylvania State University | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 41 | Advanced Computer Science with Internet Economics | University of Liverpool | unresolved | The university lists Advanced Computer Science, but we found no current program with Internet Economics. |
| 42 | MSc Computer Vision Applications to Critical Infrastructure | University of Leeds | unresolved | The old link leads to another Leeds program, and no current program has this name. |
| 43 | Computer Science with Business Enterprise Systems | University of York | wrong_level | The stored link is an undergraduate MEng course, not a master's program. |
| 45 | Data Science for Health and Biomedicine | University College London | unresolved | The official list for 2027 has no program with this name. |
| 48 | Computational Prediction of Crystallographic Texture Evolution in Metals | Imperial College London | wrong_level | The stored link was a list of PhD projects, not a master's program. |
| 51 | Computer Science with Mobile and Secure Systems | University of Southampton | wrong_level | The stored link is an undergraduate MEng course, not a master's program. |
| 52 | Computer Games Development | Queen's University Belfast | wrong_level | The stored link is an undergraduate MEng course, not a master's program. |
| 56 | Software Engineering for Industrial Applications | Hof University of Applied Sciences | unresolved | The Graduate School page no longer shows this program where we looked. |
| 58 | Data Engineering | Jacobs University Bremen | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 60 | Software Systems Engineering | RWTH Aachen University | closed | The university is phasing this program out. |
| 66 | Electrical and Computer Engineering | University of Kaiserslautern | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 72 | Computer Science (JIM) | Darmstadt University of Applied Sciences | unresolved | The university's current page for this joint master's program could not be found. |
| 73 | Distributed Software Systems | Technical University of Darmstadt | closed | The university closed this program at the end of the summer semester 2023. |
| 75 | Data Science | Ludwig Maximilians University Munich | closed | The last students started in the winter semester 2024/25. |
| 79 | Web Science | TH Köln – University of Applied Sciences | closed | The university stopped this program. Applications ended with the winter semester 2024/25. |
| 83 | Big Data Science | Queen Mary University of London | unresolved | The old page is gone. The university now offers several computing programs, and none has this name. |
| 84 | Computer Science | Queen Mary University of London | unresolved | The old page is gone. The university now offers several computing programs, and none has this name. |
| 87 | Advanced Computer Science | University of Reading | unresolved | The program page is gone, and we found no current page. |
| 89 | Electronic, Electrical and Computing Engineering (Magnetic Resonance Imaging and Spectroscopy Specialism) | University of Birmingham | unresolved | The stored link is a scholarship page, and we found no current program with this name. |
| 91 | Computer Science with Artificial Intelligence | University of Southampton | unresolved | The university's current pages did not show this program's text to our reader. |
| 92 | Business Analytics with specialisation in Computer Science | University College London | unresolved | The official list for 2027 has no program with this name. |
| 93 | Computer Science with Artificial Intelligence | University of York | wrong_level | The stored link is an undergraduate MEng course, not a master's program. |
| 94 | MSc in Computing (Machine Learning) | Imperial College London | duplicate of 50 | Imperial now offers one course for artificial intelligence and machine learning. Program 50 is that course. |
| 95 | Data Science with specialisation in Computer Science | University College London | unresolved | The official list for 2027 has no program with this name. |
| 96 | Software Engineering | Queen's University Belfast | wrong_level | The stored link is an undergraduate MEng course, not a master's program. |
| 97 | Computer Science | Queen's University Belfast | wrong_level | The stored link is an undergraduate MEng course, not a master's program. |
| 102 | Computer Science with Specialization in Intelligent Robotics | University of Southern California | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 105 | M.S. in Computer Science | University of Illinois at Chicago | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 109 | Computer Science | University of South Florida | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 110 | Artificial Intelligence Specialization | Stanford University | wrong_level | This is a specialization inside the master's in computer science, not a program of its own. |
| 111 | Computer Science | The George Washington University | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |
| 114 | Data Science | Emory University | unresolved | The department now shows a master's in computer science and no data science program. The rules shown are for computer science. |
| 116 | Data Science | Brown University | unresolved | The university's website refuses automatic reading, so we could not confirm the program. |

New official names (shown next to the old name):

- 5 Management and Data Science: Artificial Intelligence and Data Science (M.Sc.)
- 9 Computer and Systems Engineering: Research in Computer & Systems Engineering (M.Sc.)
- 49 Computer Science: MSc in Advanced Computer Science
- 50 MSc in Computing (Artificial Intelligence): Computing (Artificial Intelligence and Machine Learning) MSc
- 78 Web Science: Web and Data Science (M.Sc.)
- 108 Master of Science in Data Science: MS in Applied Data Science
- 113 Information Security: Cybersecurity (Information Security), MS
- 115 Computer Engineering: Computer Science, MS (Computer Engineering specialization)

## Work for a person

| ID | Program | University | Missing | Where to look |
|---|---|---|---|---|
| 13 | Applied Computer Science | SRH University of Applied Sciences Heidelberg | deadline, requirements | [official page](https://www.srh-university.de/en/master/applied-computer-science/i/) Open the official page yourself. |
| 21 | Information Security Policy and Management | Carnegie Mellon University | fee, requirements | [official page](https://www.heinz.cmu.edu/programs/information-security-policy-management-master/) The admission rules are on a separate page that we could not find. |
| 26 | Computer Science and Engineering | University of Notre Dame | fee | [official page](https://cse.nd.edu/graduate/ms-in-computer-science-and-engineering/)  |
| 27 | Management of Information Technology | University of Virginia | fee | [official page](https://www.commerce.virginia.edu/ms-mit/admissions/eligibility)  |
| 30 | Computer Science | Brown University | fee, deadline, requirements | [official page](https://cs.brown.edu/degrees/masters/) The full list of requirements is on a page that refuses automatic reading. |
| 31 | Human Computer Interaction | Iowa State University of Science and Technology | fee, deadline, requirements | [official page](https://hci.iastate.edu/) The admission pages refuse automatic reading. Open them yourself. |
| 32 | Computer Science | Rutgers University | fee | [official page](https://www.cs.rutgers.edu/academics/graduate/m-s-program/admission-requirements)  |
| 33 | Computer Science | Texas A&M University | fee, requirements | [official page](https://catalog.tamu.edu/graduate/colleges-schools-interdisciplinary/engineering/computer-science/ms/) The page says that the requirements are inside the application system EngineeringCAS. |
| 36 | Computer Science and Applications | Virginia Polytechnic Institute and State University (Virginia Tech) | fee, requirements | [official page](https://website.cs.vt.edu/academic/graduate/ApplicationDeadlines.html) The page does not state the degree requirements. The Blacksburg M.Eng. takes only Virginia Tech and partner students. |
| 39 | Computer Science | The University of New Mexico | fee, deadline, requirements | [official page](https://www.cs.unm.edu/admissions/international-graduate-admissions.html) The page does not say which bachelor's degrees are accepted. |
| 40 | Human-Computer Interaction | Georgia Institute of Technology | fee, deadline | [official page](https://mshci.gatech.edu/admissions/requirements)  |
| 44 | Software and Systems Security | University of Oxford | fee, deadline, requirements | [official page](https://www.ox.ac.uk/admissions/graduate/courses/msc-software-and-systems-security) The site does not answer automated reading. Open each course page, section "Fees" and "Entry requirements". |
| 46 | Computer Graphics Vision and Imaging | University College London | deadline, requirements | [official page](https://www.ucl.ac.uk/prospective-students/graduate/) The program page of the university refuses automatic reading. Open it yourself for the requirements. |
| 47 | Mathematics and Foundations of Computer Science | University of Oxford | fee, deadline, requirements | [official page](https://www.ox.ac.uk/admissions/graduate/courses/msc-mathematics-and-foundations-computer-science) The site does not answer automated reading. Open each course page, section "Fees" and "Entry requirements". |
| 49 | Computer Science | University of Oxford | fee, deadline, requirements | [official page](https://www.cs.ox.ac.uk/admissions/graduate/) The site does not answer automated reading. Open each course page, section "Fees" and "Entry requirements". |
| 65 | Computer Science | University of Bonn | deadline, requirements | [official page](https://www.informatik.uni-bonn.de/en/studies/master-programs/master-computer-science) The admission rules are on a separate page that we did not read. |
| 67 | Euroin Software Engineering (EMSE) | University of Kaiserslautern | fee, deadline, requirements | [official page](https://emse.fi.upm.es/en/) The admission rules are on a separate page that we did not read. |
| 74 | Software Engineering for Embedded Systems | University of Kaiserslautern | deadline, requirements | [official page](https://fernstudium.rptu.de/en/distance-learning-programmes/technology-engineering-and-natural-sciences/software-engineering-for-embedded-systems) The admission rules refer to the examination regulations. |
| 77 | Game Development and Research | TH Köln – University of Applied Sciences | fee, deadline, requirements | [official page](https://colognegamelab.de/study-programs/ma-game-development-and-research/) The requirements are not in the text that we could read. |
| 81 | Advanced Computer Science | The University of Manchester | fee, deadline, requirements | [official page](https://www.manchester.ac.uk/study/masters/) The course search could not be read. Find the course page and read "Fees" and "Entry requirements". |
| 88 | Software Engineering | University of Oxford | fee, deadline, requirements | [official page](https://www.ox.ac.uk/admissions/graduate/courses/msc-software-engineering) The site does not answer automated reading. Open each course page, section "Fees" and "Entry requirements". |
| 90 | Human-Computer Interaction | University College London | deadline, requirements | [official page](https://www.ucl.ac.uk/prospective-students/graduate/) The program page of the university refuses automatic reading. Open it yourself for the requirements. |
| 98 | Computer Science | University College London | deadline, requirements | [official page](https://www.ucl.ac.uk/prospective-students/graduate/) The program page of the university refuses automatic reading. Open it yourself for the requirements. |
| 99 | Master in Computer Science | Columbia University | requirements | [official page](https://www.cs.columbia.edu/education/ms/) The school's requirements page refuses automatic reading. Open it yourself. |
| 100 | M.S. in Computer Science | University of Florida | fee, deadline | [official page](https://cise.ufl.edu/admissions/graduate/)  |
| 101 | Computer Science | Cornell University | fee | [official page](https://www.cs.cornell.edu/master-science-computer-science/apply)  |
| 103 | Computer Science | California State University | fee, requirements | [official page](https://ext.csuci.edu/programs/graduate/ms-computer-science/admissions.htm) The page does not state the English test score for international applicants. |
| 104 | Computer Science and Engineering | University of California | fee, deadline, requirements | [official page](https://cse.ucsd.edu/graduate/admissions) The page does not list all application documents. |
| 106 | Computer Science | University of North Carolina at Chapel Hill | fee, deadline, requirements | [official page](https://catalog.unc.edu/graduate/schools-departments/computer-science/) The catalog states no minimum scores. It asks for the application by early January. |
| 107 | Data Science | Indiana University Bloomington | fee, deadline | [official page](https://luddy.iu.edu/admissions/graduate/index.html)  |
| 112 | Computer Sciences | University of Massachusetts at Amherst | fee, requirements | [official page](https://www.cics.umass.edu/academics/ms-computer-science-campus) The admission rules are on a separate page that did not open. |
| 113 | Information Security | Georgia Institute of Technology | fee, requirements | [official page](https://gradapp.gatech.edu/portal/program-info?cmd=view-program&program=27094a7f-0c5f-58d5-c94b-b8d6a023da39) The page does not list the application documents in the text that we read. |
| 115 | Computer Engineering | University of Nebraska–Lincoln | fee | [official page](https://catalog.unl.edu/graduate-professional/programs/comp-ms/)  |
| 118 | Computer Science | University of Sheffield | fee, deadline | [official page](https://sheffield.ac.uk/postgraduate/taught/courses/2027/computer-science-msc) The fee is loaded by a lookup form. Open the course page, section "Fees and funding". |
| 119 | Advanced Computer Science | University of Sheffield | fee, deadline | [official page](https://sheffield.ac.uk/postgraduate/taught/courses/2027/advanced-computer-science-msc) The fee is loaded by a lookup form. Open the course page, section "Fees and funding". |
| 120 | Data Science | University of Sheffield | fee, deadline | [official page](https://sheffield.ac.uk/postgraduate/taught/courses/2027/data-science-msc) The fee is loaded by a lookup form. Open the course page, section "Fees and funding". |
