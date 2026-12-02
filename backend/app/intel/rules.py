"""
Rule-based Job Intelligence extraction (Agent 2). Fixed order from the plan:
structured ATS fields (source "api") -> rules / regex / ontology (source "rule") -> [LLM later, only for empty fields].
A rule never invents a value: what the JD does not say stays None ("unknown"). Restrictions are only ever
recorded as present (with the quote that says so); their absence is unknown, never "no restriction".

    extract(JobInput(...)) -> dict  (the Job Intelligence Object; see FIELDS in app/intel/schema.py)

Every filled field is {"value": ..., "source": "api" | "rule", "evidence": "<exact text from the JD>" | None}.
Standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from app.intel import ontology
from app.intel.clean import clean_text, split_sections

RULES_VERSION = "rules-24"


@dataclass
class JobInput:
    title: str | None = None
    company: str | None = None
    description: str | None = None
    location_raw: str | None = None
    countries_allowed: str | None = None
    workplace_type: str | None = None   # remote | hybrid | onsite (from the source)
    job_type: str | None = None         # full_time | contract | contract_to_hire | part_time | internship
    employment_type: str | None = None
    seniority: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    salary_period: str | None = None
    tags: str | None = None
    posted_at: datetime | None = None
    source: str | None = None           # e.g. remoteok: a remote-only board
    country: str | None = None          # jobs.country ("Canada", ...): the currency of a bare "$" (rules-21)


def _f(value, source: str, evidence: str | None = None) -> dict:
    return {"value": value, "source": source, "evidence": evidence}


def _quote(text: str, start: int, end: int, width: int = 90) -> str:
    """The line around a match, trimmed: the exact words that support a value."""
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end)
    le = len(text) if le == -1 else le
    a, b = max(ls, start - width), min(le, end + width)
    q = text[a:b].strip(" -•\t")
    return ("…" if a > ls else "") + q + ("…" if b < le else "")


def _first(pattern: re.Pattern, text: str):
    m = pattern.search(text)
    return (m, _quote(text, m.start(), m.end())) if m else (None, None)


# A sentence of legal / privacy / application boilerplate never gives a value ("evaluate your application for employment or an
# independent contractor role, as applicable" is not a freelance job). Used for engagement; eval-auto counts it for every field.
BOILERPLATE_SENTENCE = re.compile(
    r"personal (?:information|data)|privacy|data protection|\bgdpr\b|\bccpa\b|as applicable|where applicable|"
    r"equal (?:employment )?opportunit|\beeo\b|e-verify|without regard to|protected (?:veteran|characteristic|status)|"
    r"reasonable accommodation|background (?:check|screening)|your application for employment|"
    r"(?:evaluate|process|review) your (?:application|candidacy)|recruit(?:ment|ing) (?:fraud|scam)|we will never ask|"
    r"applicant (?:notice|privacy)|candidate privacy|terms of use|cookie|form i-9|\bi-9\b|arrest (?:and|or) conviction|"
    r"fair chance|criminal histor|selection for training|rates of pay or other forms of compensation|"
    r"terms and conditions of employment", re.I)
# A boilerplate-looking sentence that still states a real requirement keeps its restriction ("Holder does not sponsor
# applicants", "must be a U.S. person (ITAR)").
RESTRICTION_KEEP = re.compile(r"u\.?s\.? persons?\b|\bitar\b|export control|"
                              r"\b(?:do|does|will|can|cannot|unable to)(?:\s*not|n't)?\s+(?:\w+\s+)?sponsor|"
                              r"\bmust (?:be|have|hold|possess)\b|\bcitizens? only\b", re.I)


SENTENCE_END = re.compile(r"(?<!\b[A-Za-z])[.!?](?=\s|$)|\n")  # "U.S." and "e.g." do not end a sentence


def _sentence(text: str, start: int, end: int) -> str:
    a = 0
    for m in SENTENCE_END.finditer(text, 0, start):
        a = m.end()
    m = SENTENCE_END.search(text, end)
    return text[a:m.start() if m else len(text)]


def _first_real(pattern: re.Pattern, text: str, skip: re.Pattern | None = None, keep: re.Pattern | None = None):
    """First match that is not inside a boilerplate sentence (nor a `skip` sentence). A `keep` sentence is never boilerplate."""
    for m in pattern.finditer(text):
        sent = _sentence(text, m.start(), m.end())
        if skip is not None and skip.search(sent):
            continue
        if BOILERPLATE_SENTENCE.search(sent) and not (keep is not None and keep.search(sent)):
            continue
        return m, _quote(text, m.start(), m.end())
    return None, None


TITLE_CONTRACT = re.compile(r"(?:[-–|,(\[]\s*)(?:contract(?:or)?|temp(?:orary)?|fixed[- ]term)\s*[)\]]?\s*(?:[-–|,]|$)|"
                            r"^(?:contract|temp)\s*[-–:|]", re.I)
TITLE_INTERN = re.compile(r"\bintern(?:ship)?s?\b|\bco-?op\b|werkstudent|working student|stagiaire|praktik\w*|"
                          r"\bapprentice(?:ship)?\b|\bstage\b", re.I)
TITLE_PART_TIME = re.compile(r"^(?:[A-Z]{2}_)?PT\b|\bPT[ _-]+(?=[A-Z])|\(PT\)|\bP/T\b|\bpart[- ]time\b")
FULL_TIME_TOO = re.compile(r"\bfull[-_ ]?time\b", re.I)  # "Full-time and part-time are available": not a part-time job
# rules-24 (eval-auto on live data, 1 Dec: part-time was the biggest engagement error):
# part-time named only as an option ("open to conversations about part-time hours", "Part-time shifts available",
# "seeking part-time, flexible, or supplemental work") is not this job's type
PART_TIME_OPTION = re.compile(r"\bopen to (?:\w+\s+){0,3}part[- ]time|\bpart[- ]time (?:shifts?|hours|options?|schedules?|"
                              r"positions?|roles?) (?:are |is )?(?:also )?available|\b(?:seeking|looking for) part[- ]time,? "
                              r"(?:flexible|or|and)\b", re.I)
# ... and part-time next to a contract word is a contract with few hours ("part-time contractor", "Type: Contract /
# Part-time", "Part-time, project-based expert evaluation work"): the engagement is the contract
PART_TIME_CONTRACT = re.compile(r"\bcontract(?:or|ors)?\b|\bproject[- ]based\b|\bfreelanc\w*|\bper[- ]project\b", re.I)
# Benefit / policy / requirement sentences mention part-time, interns or temporary staff without being about this job
# ("Part-time employee coverage ...", "This doesn't apply to part-time roles", "internship or project experience").
ENGAGEMENT_POLICY = re.compile(r"\b(?:coverage|benefits?|eligib\w*|401\(k\)|prorated|compensation will be adjusted|"
                               r"(?:does not|doesn't|do not) apply|have access to|welcome to apply|experience|pipelin\w*|"
                               r"for (?:part-time|full-time|temporary) (?:roles|positions|employees)|whether you|may include the following|"
                               r"available for this|or equivalent|equivalent (?:training|qualification|experience)|qualifications?|"
                               r"developing|opportunities (?:for|across|in)|avantages|mutuelle|"
                               # German requirement sentences: "erste Erfahrungen durch Praktika", "Kenntnisse aus ..."
                               r"erfahrung\w*|kenntnisse|idealerweise|wünschenswert|abgeschlossene\w*|studium)\b|"
                               r"\bif (?:you are|this is)\b", re.I)
# "a background as a freelancer": experience, not this job
FREELANCE_SKIP_WORDS = r"|\bnot open to\b|\bbackground\b|\bexperience (?:as|working as|in)\b|\bpreviously\b|\bformer\b"
# "1099 contractors and Corp-to-Corp arrangements will not be considered": a W2-only statement, not a contract type
ENGAGEMENT_NEGATED = re.compile(r"\bwill not be (?:considered|accepted)|\bnot (?:be )?(?:considered|accepted|eligible|allowed)\b|"
                                r"\bno (?:1099|c2c|corp[- ]to[- ]corp|freelanc\w*|contractors?)\b|\bonly open to\b.{0,60}\bw-?2|\bnot open to\b", re.I)
FREELANCE_SKIP = re.compile(ENGAGEMENT_NEGATED.pattern + FREELANCE_SKIP_WORDS, re.I)


# ---------------------------------------------------------------- role

ROLE_FAMILIES: list[tuple[str, re.Pattern]] = [  # first match on the title wins
    ("servicenow", re.compile(r"servicenow|service now|\bitsm\b|\bitom\b|\bcmdb\b|\bhrsd\b", re.I)),
    ("salesforce", re.compile(r"salesforce|\bsfdc\b|\bcpq\b|mulesoft|vlocity|omnistudio|marketing cloud|sales cloud|service cloud|"
                              r"experience cloud|commerce cloud|pardot", re.I)),
    ("sap", re.compile(r"\bsap\b|s/?4\s?hana|\babap\b|successfactors|\bariba\b", re.I)),
    ("microsoft_dynamics_power", re.compile(r"dynamics|\bd365\b|power platform|power apps|powerapps|power automate|sharepoint", re.I)),
    ("enterprise_apps", re.compile(r"\bhcm cloud|\berp cloud|\bscm cloud|\bfusion\b|functional consultant|workday|oracle (?:ebs|fusion|cloud|hcm|financials|erp|apps|r12)|\berp\b|peoplesoft|netsuite|"
                                   r"jd ?edwards|\bjde\b|\binfor\b|guidewire|duck creek|pega|appian|outsystems|mendix|"
                                   r"mainframe|cobol|\bas/?400\b|epic (?:analyst|consultant|certified)|cerner|veeva|murex|"
                                   r"temenos|kronos|\bukg\b|adp (?:workforce|consultant)|coupa|anaplan|blue ?yonder|kinaxis|"
                                   r"manhattan (?:wms|scale)|siebel|hyperion|\bepm\b|onestream|blackline|ivalua|"
                                   r"shopify|bloomreach|magento|adobe (?:commerce|experience manager)|\baem\b|sitecore|optimizely|"
                                   r"contentful|commercetools|bigcommerce", re.I)),
    ("qa_testing", re.compile(r"\bqa\b|quality (?:assurance|engineer)|\btest(?:er|ing)?\b|\bsdet\b|automation engineer", re.I)),
    ("data_science_ai", re.compile(r"statistical programm\w*|machine learning|\bml\b|"
                                   r"(?<!data engineer )(?<!mobile engineer )\bai(?:/ml)?\s+(?:engineer|developer|researcher|architect|"
                                   r"specialist|scientist|lead|consultant|software engineer|platform|applied)|\bapplied ai\b|"
                                   r"^ai\b(?![\s-]+(?:product|neobank|finance|enablement|sales|marketing|account|business))|"
                                   r"\b(?:head|director|vp) of ai\b|data scien|(?:applied|ml|ai|machine learning|nlp|decision|quantitative) scientist|\bllm\b|genai|generative|nlp|computer vision|deep learning", re.I)),
    ("data_engineering", re.compile(r"data engineer|\betl\b|data warehouse|big data|data platform|analytics engineer|databricks|snowflake|\bbi\b|business intelligence|data analyst|power bi|tableau", re.I)),
    ("devops_cloud", re.compile(r"devops|\bsre\b|site reliability|cloud|platform engineer|infrastructure|kubernetes|\baws\b|azure|\bgcp\b|devsecops", re.I)),
    ("it_support_infra", re.compile(r"\bit systems? support|\bsystems support|end[- ]user (?:compute|computing|support|services)|sql server|infraestructura|ingenier[oa](?:/a)? de sistemas|help ?desk|service desk|desktop support|it support|systems? administrator|database administrator|\bdba\b|"
                                    r"linux administrator|windows administrator|sysadmin|\bnetwork(?:ing)?\b|lan/?wan|wireless|\bnoc\b|"
                                    r"it technician|data cent(?:er|re) tech|moveit|managed file transfer|\bmft\b|citrix|vmware|active directory|"
                                    r"windows server|microsoft windows|\badministrator\s*l\d|oracle (?:administration|dba|exadata|db\b|database)|"
                                    r"storage (?:engineer|admin)|telecom|voip|unified communications|control-?m\b|autosys|job schedul\w*|"
                                    r"service integrat\w*|track manager|tower manager|support (?:&|and) operations", re.I)),
    ("security", re.compile(r"secur|cyber|\bsoc\b|penetration|\biam\b|identity|zscaler|palo alto|fortinet|crowdstrike|firewall|"
                            r"\bdlp\b|privacy|data protection|\bdpo\b|it compliance|it risk|it audit|\bgrc\b", re.I)),
    ("software_engineering", re.compile(r"\bsde\b|\bswe\b|software dev|software|developer|seniorengineer|\brpa\b|uipath|automation anywhere|blue prism|firmware|embedded|"
                                        r"applications? development|application developer|\bengineer|programmer|full[- ]?stack|front[- ]?end|back[- ]?end|\bweb\b|mobile|\bios\b|android|\.net|java|python|react|node|golang|architect", re.I)),
    ("business_analysis", re.compile(r"business analyst|systems analyst|business systems (?:analyst|consultant)|functional (?:consultant|analyst)|product owner", re.I)),
    ("project_delivery", re.compile(r"project (?:manager|management|coordinator|lead)|program(?:me)? (?:manager|coordinator)|scrum master|"
                                    r"agile coach|delivery manager|\bpmo\b|release manager", re.I)),
    ("product_design", re.compile(r"product manager|\bux\b|ui designer|product design|designer|\bartist\b|animator|motion design", re.I)),
]
NON_TECH = re.compile(  # jobs Ziventra does not staff; whole words only ("Device Driver Engineer" is not a driver)
    r"\btax (?:administrator|accountant|analyst|manager|associate|specialist|preparer|director)|customer (?:solutions|success|support|service|experience) (?:associate|specialist|representative|manager|agent|coordinator)|\b(?:nurse|nursing|rn|lpn|cna|physician|doctor|surgeon|therapist|therapy|pharmacist|pharmacy|dental|dentist|"
    r"medical (?:assistant|coder|biller|records)|clinical (?:research|nurse|coordinator)|caregiver|patient|veterinar\w*|"
    r"phlebotom\w*|radiolog\w*|sonograph\w*|psychologist|counselor|social worker|"
    r"driver|courier|delivery (?:driver|associate|specialist|person)|warehouse|forklift|picker|packer|material handler|loader|"
    r"cashier|retail|store|merchandis\w*|barista|cook|chef|server|bartender|dishwasher|housekeep\w*|janitor|custodian|"
    r"cleaner|landscap\w*|groundskeeper|security (?:guard|officer)|guard|"
    r"electrician|plumber|hvac|mechanic|welder|machinist|carpenter|painter|assembler|technician|installer|"
    r"production (?:worker|associate|supervisor|operator)|operator|laborer|construction|foreman|"
    r"sales|account (?:executive|manager|director|representative)|business development|bdr|sdr|"
    r"customer success|customer service|customer support representative|call center|"
    r"marketing|brand|communications|public relations|content (?:writer|strategist|marketing)|copywriter|social media|"
    r"recruiter|recruiting|talent acquisition|sourcer|human resources|hr|payroll|benefits|people partner|"
    r"accountant|accounting|bookkeep\w*|controller|auditor|audit|tax|treasury|financial (?:analyst|advisor|planner)|"
    r"accounts (?:payable|receivable)|billing|collections|underwriter|claims|actuar\w*|loan officer|banker|teller|"
    r"attorney|lawyer|counsel|paralegal|legal|compliance officer|"
    r"teacher|tutor|professor|instructor|lecturer|principal teacher|admissions|"
    r"receptionist|administrative|admin assistant|executive assistant|office manager|secretary|clerk|data entry|"
    r"real estate|property manager|leasing|insurance agent|travel|hospitality|front desk|concierge|event|"
    r"buyer|procurement|purchasing|planner|scheduler|dispatcher|logistics coordinator|"
    r"operations (?:manager|associate|coordinator|supervisor|specialist)|supply chain (?:analyst|planner|manager|coordinator)|"
    r"graphic designer|interior designer|fashion|photographer|videographer|journalist|editor|"
    r"strategy|chief of staff|(?:business )?unit head|head of (?:strategy|finance|marketing|sales|people|hr|operations|visitor|growth|partnerships)|"
    r"general manager|personal assistant|executive (?:admin|partner)|founder'?s (?:associate|office)|special officer|"
    r"inventory|shipping|receiving|child ?care|educator|early (?:childhood|learning)|oosh|substitute|care assistant|support worker|"
    r"non-?voice|voice process|process (?:associate|manager|excellence|governance)|bpo|back office|kyc|aml|custody|settlements?|"
    r"reconciliation|record to report|invoice to pay|procure to pay|p2p|order to cash|relationship manager|client manager|banking|"
    r"wealth|lending|capital markets?|equity|brokerage|trading|trader|derivatives|fx|foreign exchange|structurer|fincrime|"
    r"financial crime|payment integrity|risk control|market risk|credit risk|business consulting|regulatory|assurance|valuation|"
    r"parthenon|deal desk|compensation|planning analyst|customer experience|client services|service (?:representative|section)|"
    r"sales operations?|channel (?:manager|account)|partner manager|alliance|key accounts?|district manager|"
    r"branch (?:director|manager)|hospital manager|shift supervisor|team leader|supervisor|host|baker|gardener|caretaker|livestock|"
    r"referee|athletic trainer|upholstery|sewing|avionics|aircraft|placard|crane|rigging|grinder|machine operator|cdl|truck|"
    r"preconstruction|estimation|tendering|campaigns?|media relations|advocacy|gift officer|fundraising|development assistant|"
    r"law clerk|litigation|instructional designer|medical writer|coding specialist|dialysis|mri|x-?ray|ultrasound|chemist|"
    r"laborator\w*|immunoassay|assay|radiation protection|environmental|inspection|safety|loss control|flowback|stewardship|"
    r"export|import|customs|freight|merchant|sourcing|catering|virtual assistant|lead generation|employee relations|"
    r"onboarding operations|commercial (?:support|banking|associate|strategic)|financial (?:reporting|manager)|finance|"
    r"program director|business (?:specialist|supervisor|services|support|partner|execution|operations|consultant)|"
    r"services and payments|operations (?:executive|lead|head|team member|support)|operation support|claims handler|"
    r"apprentice|assistant manager|marketer|gtm|go[- ]to[- ]market|demand gen|biddable|advertising|enablement|"
    r"customer support|support specialist|field support representative|resource optimization|condition monitor|quality sector|"
    r"optometrist|optician|fulfil?l?ment|bar staff|meat cutter|butcher|performance market\w*|"
    r"estimator|managing director|affiliate|vision cent(?:er|re)|optical|interpreters?|translators?|credit (?:and|&)|"
    r"credit analyst|ar analyst|accounts receivable|fund servicing|supply chain|restaurant|shift leader|backroom|valuations?|"
    r"auxiliaire|aide|cariste|millwright|logistics|talent management|partnerships?|hourly management|biomanufacturing|"
    r"one day hiring|data collector|financial operations|ventas|verk[äa]ufer\w*|vendeur|vendedor|placement)\b",
    re.I,
)
# "Marketing Cloud Developer", "Retail Software Engineer", "Sales Engineer": a builder word keeps it technical.
TECH_GUARD = re.compile(r"\b(?:developers?|engineers?|engineering|programmers?|architects?|devops|sre|scientists?|"
                        r"(?:systems?|network|database|salesforce|servicenow|it|cloud|linux|unix|windows|sap|workday|platform|"
                        r"security|m365|o365|sharepoint|jira|crm|erp|identity|exchange|vmware|citrix|azure|aws|server) "
                        r"administrators?|dba|sdet|desktop|help ?desk|service desk|it (?:technician|support)|"
                        r"data cent(?:er|re) technician|network technician|technical support|systems analyst|"
                        r"applications? (?:analyst|developer|development)|technical (?:lead|specialist|consultant|architect)|"
                        r"it (?:operations|ops|specialist|analyst|support|technician|engineer|administrator|coordinator)|it systems?|"
                        r"end[- ]user (?:compute|computing|support|services)|production support|infraestructura|"
                        r"infrastructure (?:engineer|specialist|analyst|administrator|support|lead|architect|manager)s?|"
                        r"sql server|erp|sde|swe|software)\b", re.I)
# A named business platform keeps a domain word technical ("SAP Finance Consultant", "Workday Payroll Analyst"),
# unless the title is a sales role ("Oracle Account Executive").
# Administrators who are not IT ("Warehouse Administrator"): non-tech even though "administrator" is a builder word.
NON_IT_ADMIN = re.compile(r"\b(?:warehouse|claims|office|benefits|contract|program|payroll|hr|clinic|school|store|property|fleet|"
                          r"transport|client services|data entry|sales|account|billing)\s+administrators?\b", re.I)
PLATFORM_GUARD = re.compile(r"\b(?:sap|oracle|workday|dynamics|d365|servicenow|netsuite|peoplesoft|kronos|ukg|coupa|ariba|anaplan|"
                            r"blackline|hyperion|guidewire|s/?4\s?hana|erp|salesforce|sfdc|mulesoft|(?:marketing|sales|service|commerce) cloud)\b", re.I)
SALES_TITLE = re.compile(r"\b(?:sales|account (?:executive|manager|director|representative)|business development|recruit\w*)\b", re.I)
# Engineers who are not IT: kept apart so they never count as tech.
OTHER_ENGINEERING = re.compile(
    r"\b(?:vdc|bim|mep|mechanical|civil|electrical|structural|chemical|process|manufacturing|industrial|mechatronics|aerospace|"
    r"biomedical|environmental|geotechnical|petroleum|mining|nuclear|hvac|piping|plumbing|validation|packaging|"
    r"facilities|field service|rf|asic|fpga|pcb|hardware|analog|power systems|controls?|procurement|maintenance)"
    r"(?:\s+(?!software|data|cloud|devops|network|systems?|ai|ml|it\b)[\w&-]+)?\s+(?:design\s+)?engineer|"
    r"(?<!it )(?<!software )(?<!data )(?<!cloud )(?<!network )\bproject engineer|\bengineering technician|"
    r"supplier quality|design assurance|machine design|manufacturing quality|signal (?:&|and) power integrity|\b(?:signal|power) integrity|\bpost-silicon|ing[ée]nierie m[ée]canique|\bm[ée]canique\b|"
    r"\barchitectural\b|\b(?:project|landscape|building|interior) architect", re.I)
# Recruiters are never tech, whatever they recruit ("Contract Engineering Recruiter").
SECURITY_IT = re.compile(r"\binformation (?:systems? )?security officer|\bisso\b|\bissm\b|cyber ?security officer", re.I)
# Guards, healthcare oversight and content / UGC roles are not IT, whatever "security" / "engineer" says
GUARD_AND_CONTENT = re.compile(r"\b(?:unarmed|armed) security|\bsecurity (?:guard|officer|oversight)|loss prevention|"
                               r"\bhealthcare (?:support|security)|\bugc\b|content (?:strategist|creator|writer|marketing)|"
                               r"demand generation|\bgrowth (?:&|and|marketing|manager|lead)", re.I)
RECRUITER = re.compile(r"\brecruit(?:er|ers|ing|ment)\b|\bsourcer\b|talent acquisition|\bbusiness developer", re.I)
# A business title with a clear platform in the mandatory skills becomes that platform (Kratika, 26 Nov): "Operations
# Specialist" with SAP MM + SAP EWM. Not for business-facing titles that only USE the tool ("Account Executive" + Salesforce).
GENERIC_ROLE = re.compile(r"\b(?:consultants?|analysts?|specialists?|managers?|administrators?|coordinators?|associates?|"
                          r"leads?|officers?|owners?|experts?)\b", re.I)
BUSINESS_FACING = re.compile(r"\b(?:sales|account (?:executive|manager|director|representative)|business development|"
                             r"customer success|marketing|recruit\w*|talent|hr|human resources|people|inventory|warehouse|store|"
                             r"retail|drivers?|nurs\w*|actuar\w*|compensation|procurement|purchasing|finance|financial|accounting|"
                             r"legal|audit\w*|assurance|tax|clinical|medical|customers?|sourcing|travel|expense|t&e|metadata|clerk|"
                             r"technician|intern|payroll|accountant|accounts (?:payable|receivable)|p2p|supervisor)\b", re.I)
STRONG_SKILL_FAMILIES = {"servicenow", "salesforce", "sap", "microsoft_dynamics_power", "enterprise_apps", "data_engineering",
                         "security"}
# Tech titles that name no stack: the skills decide, else "tech_other" (tech, family unknown).
GENERIC_TECH = re.compile(
    r"\b(?:technical writer|technical leader|werkstudent|working student|technical lead|tech lead|technology lead|track lead|tower lead|development lead|chief technology officer|cto|"
    r"head of (?:engineering|technology|it|software|platform|data)|(?:vp|director),? (?:of )?engineering|engineering director|"
    r"lead engineer|member of technical staff|mts|programmer analyst|"
    r"technology analyst|technical analyst|it (?:consultant|analyst|specialist|manager|lead|engineer)|"
    r"technical (?:consultant|specialist|architect|manager)|solutions? (?:architect|engineer|consultant)|"
    r"sde|swe|software development engineer|associate consultant|senior consultant|consultant|"
    r"developer|engineer|specialist|analyst|associate|lead)\b", re.I)
SPECIFIC_SOFTWARE = re.compile(
    r"\b(?:java|python|\.net|c#|react|angular|node|front[- ]?end|back[- ]?end|full[- ]?stack|mobile|ios|android|golang|"
    r"ruby|php|scala|rust|c\+\+|web|ui|embedded|firmware|game)\b", re.I)
SOFTWARE_STACK = re.compile(r"\.net\b|\b(?:java|dotnet|angular|react|node(?:\.?js)?|python|c#|golang|php|ruby|typescript|"
                            r"full[- ]?stack|front[- ]?end|back[- ]?end)(?![\w])", re.I)
MANUFACTURING_DEPT = re.compile(r"\b(?:manufacturing|mechanical|electrical|hardware engineering|facilities|production|"
                                r"construction|civil|aerospace|automotive)\b", re.I)
DESIGNER = re.compile(r"\b(?:ui|ux|ui/ux|ux/ui|product|visual|graphic|interaction|web|mobile ui|motion|brand)\s+designer\b", re.I)
PRODUCT_ROLE = re.compile(r"\b(?:product (?:manager|owner|lead|director|head|management)|head of product|"
                          r"(?:vp|director),? (?:of )?product|chief product officer|cpo)\b", re.I)
PLATFORM_TITLE = re.compile(r"salesforce|servicenow|\bsap\b|dynamics|\bd365\b|workday", re.I)
PLATFORM_ONLY = {"servicenow", "salesforce", "sap", "microsoft_dynamics_power"}
TECH_FAMILIES = {"servicenow", "salesforce", "sap", "microsoft_dynamics_power", "qa_testing", "data_science_ai",
                 "data_engineering", "devops_cloud", "security", "software_engineering", "it_support_infra", "tech_other",
                 "enterprise_apps"}

PLATFORM_FAMILY = {"servicenow": "servicenow", "salesforce": "salesforce", "sap": "sap", "microsoft": "microsoft_dynamics_power",
                   "data": "data_engineering", "software": "software_engineering", "cloud": "devops_cloud", "qa": "qa_testing",
                   "ai": "data_science_ai", "security": "security", "workday": "enterprise_apps", "oracle": "enterprise_apps"}

SENIORITY: list[tuple[str, re.Pattern]] = [
    ("intern", re.compile(r"\bintern(ship)?\b|\bco-?op\b|apprentice|werkstudent|working student|stagiaire|praktik\w*|\baprendiz", re.I)),
    ("executive", re.compile(r"\b(?:vp|vice president|director|head of|chief|cto|cio)\b", re.I)),
    ("manager", re.compile(r"\bmanager\b|\bmgr\b", re.I)),
    ("architect", re.compile(r"\barchitect\b", re.I)),
    ("lead", re.compile(r"\b(?:lead|principal|staff)\b", re.I)),
    ("senior", re.compile(r"\b(?:senior|sr\.?|iii|iv)\b", re.I)),
    ("junior", re.compile(r"\b(?:junior|jr\.?|entry[- ]level|associate|graduate|trainee|early careers?|i)\b(?!-)", re.I)),
    ("mid", re.compile(r"\b(?:mid[- ]level|intermediate|ii)\b", re.I)),
]


def _skills_family(mandatory: list[str]) -> str | None:
    """Family from the JD's mandatory skills: 2+ skills, or 1 skill of a named platform (ServiceNow, Salesforce, SAP, Dynamics).
    Everyday analyst tools alone (SQL + Tableau, SharePoint + M365) give no family."""
    mandatory = [m for m in (mandatory or []) if m not in WEAK_TOOL_SKILLS]
    if not mandatory:
        return None
    counts: dict[str, int] = {}
    for sid in mandatory:
        f = family_of(sid)
        if f:
            counts[f] = counts.get(f, 0) + 1
    if not counts:
        return None
    fam = max(counts.items(), key=lambda kv: kv[1])[0]
    if fam in PLATFORM_ONLY or len(mandatory) >= 2:
        return fam
    return None


# Microsoft developer skills are software, not Dynamics / Power Platform; Azure services are cloud; SSIS / Fabric are data.
SKILL_FAMILY_OVERRIDE = {"dotnet": "software_engineering", "csharp": "software_engineering", "blazor": "software_engineering",
                         "azure_functions": "devops_cloud", "logic_apps": "devops_cloud", "azure_apim": "devops_cloud",
                         "entra_id": "security", "ssis": "data_engineering", "ssrs": "data_engineering",
                         "ms_fabric": "data_engineering", "x_plus_plus": "microsoft_dynamics_power"}


def family_of(sid: str) -> str | None:
    if sid in SKILL_FAMILY_OVERRIDE:
        return SKILL_FAMILY_OVERRIDE[sid]
    return PLATFORM_FAMILY.get(ontology.BY_ID[sid].platform) if sid in ontology.BY_ID else None


WEAK_TOOL_SKILLS = {"sql", "tableau", "power_bi", "m365", "sharepoint", "python", "excel", "looker", "qlik"}


def _strong_skills_family(mandatory: list[str]) -> str | None:
    """A platform family with 2+ of the mandatory skills (SAP MM + SAP EWM), else None. Everyday analyst tools
    (SQL, Tableau, Power BI, SharePoint, M365) do not count."""
    counts: dict[str, int] = {}
    for sid in mandatory or []:
        if sid in WEAK_TOOL_SKILLS:
            continue
        fam = family_of(sid)
        if fam in STRONG_SKILL_FAMILIES:
            counts[fam] = counts.get(fam, 0) + 1
    best = max(counts.items(), key=lambda kv: kv[1], default=(None, 0))
    return best[0] if best[1] >= 2 else None


def role_family(title: str, skill_ids: list[str], mandatory: list[str] | None = None) -> tuple[str | None, str | None]:
    """
    (family, evidence). Order:
      1. not IT work: non_tech ("Registered Nurse", "Cloud Sales Manager") or other_engineering ("Mechanical Engineer"),
         unless a builder word keeps it technical ("Marketing Cloud Developer")
      2. a title that names the area (ServiceNow, SAP, QA, Data Engineer, DevOps, Java Developer ...); a plain
         "Developer" / "Engineer" with a named platform in its mandatory skills goes to that platform
      3. a title that names no stack ("Technical Lead", "Senior Consultant"): the mandatory skills decide,
         else tech_other for clearly technical titles
      4. any other title: the mandatory skills decide; otherwise unknown (None), never a guess
    """
    t = (title or "").replace("_", " ")  # "SAP_BTP_RAP_ABAP_..." titles
    mandatory = mandatory if mandatory is not None else skill_ids
    if OTHER_ENGINEERING.search(t) or re.search(r"\b(?:vdc|bim|revit)\b", t, re.I):
        return "other_engineering", t
    if DESIGNER.search(t) and not re.search(r"\b(?:software|developer|engineer)\b", t, re.I):  # "Mobile UI Designer"
        return "product_design", t
    if PRODUCT_ROLE.search(t) and not PLATFORM_TITLE.search(t):  # "Product Manager AI Stockbroking": AI is the domain
        return "product_design", t
    if SECURITY_IT.search(t):  # "Information System Security Officer" (ISSO) is IT security
        return "security", t
    if NON_IT_ADMIN.search(t) or GUARD_AND_CONTENT.search(t) or (RECRUITER.search(t) and not re.search(r"\b(?:software|sde|swe|developers?|engineers?)\b", t, re.I)):
        return "non_tech", t
    if NON_TECH.search(t) and not TECH_GUARD.search(t) and not (PLATFORM_GUARD.search(t) and not SALES_TITLE.search(t)):
        strong = _strong_skills_family(mandatory)
        if strong and GENERIC_ROLE.search(t) and not BUSINESS_FACING.search(t):
            return strong, f"{t} | skills: {', '.join(mandatory[:4])}"
        return "non_tech", t
    skills_fam = _skills_family(mandatory)
    for fam, pat in ROLE_FAMILIES:
        if pat.search(t):
            if (fam == "software_engineering" and skills_fam and skills_fam != fam and not SPECIFIC_SOFTWARE.search(t)
                    and skills_fam in PLATFORM_ONLY):  # Kratika, 26 Nov: AWS / Docker do not turn a software title into devops
                return skills_fam, f"{t} | skills: {', '.join(mandatory[:4])}"
            return fam, t
    if skills_fam:
        return skills_fam, f"{t} | skills: {', '.join(mandatory[:4])}"
    if GENERIC_TECH.search(t) and re.search(r"\b(?:technical|tech|technology|it|software|sde|swe|mts|programmer|developer|engineer|"
                                            r"development|digitali[sz]\w*)\b", t, re.I):
        return "tech_other", t
    return None, None


# Role names that contain a level word but are not a level: "Product Manager", "Tech Lead" (a "Senior Product Manager" is senior).
ROLE_NAME_LEVEL_WORDS = re.compile(
    r"\b(?:product|project|program|programme|account|delivery|release|scrum|engagement|property|case|office|store|channel|"
    r"category|community|customer success|success|partner|relationship|campaigns?|brand|marketing|sales|operations|"
    r"hospital|branch|district|general|portfolio|change|asset|facilities|payroll|benefits) manager\b|"
    r"\b(?:product|tech|technical|track|tower|development|test|qa|project|program|team) lead\b", re.I)


def seniority_from_title(title: str) -> str | None:
    t = ROLE_NAME_LEVEL_WORDS.sub(" ", title or "")
    for level, pat in SENIORITY:
        if pat.search(t):
            return level
    return None


# ---------------------------------------------------------------- skills by section

PREFERRED_HEAD = re.compile(r"nice[- ]to[- ]have|preferred|bonus|plus|desired|desirable|good to have|optional", re.I)
REQUIRED_HEAD = re.compile(r"requirement|qualification|must[- ]have|required|what you (?:bring|need|have)|who you are|"
                           r"skills|experience|you have|you bring|minimum|basic", re.I)
PREFERRED_LINE = re.compile(r"\b(?:preferred|nice[- ]to[- ]have|a plus|is a plus|are a plus|bonus|desired|good to have|ideally)\b", re.I)
REQUIRED_LINE = re.compile(r"\b(?:must|required|mandatory|need to have|minimum of|at least|strong (?:experience|knowledge|background))\b", re.I)


def skills_by_level(title: str, text: str) -> dict[str, dict[str, str]]:
    """{"mandatory": {id: quote}, "preferred": {...}, "mentioned": {...}}; a skill sits in its strongest bucket."""
    out: dict[str, dict[str, str]] = {"mandatory": {}, "preferred": {}, "mentioned": {}}
    for sid, phrase in ontology.find_skills(title or "").items():
        out["mandatory"][sid] = title
    # context for ambiguous words comes from the whole JD
    all_found = ontology.find_skills((title or "") + "\n" + text)
    for head, body in split_sections(text):
        sect = "preferred" if PREFERRED_HEAD.search(head) else "mandatory" if REQUIRED_HEAD.search(head) else "mentioned"
        for line in body.split("\n"):
            if not line.strip():
                continue
            level = sect
            if PREFERRED_LINE.search(line):
                level = "preferred"
            elif sect == "mentioned" and REQUIRED_LINE.search(line):
                level = "mandatory"
            for sid in all_found:
                m = ontology.match_skill(sid, line)
                if not m:
                    continue
                q = _quote(line, m.start(), m.end())
                if sid in out["mandatory"]:
                    continue
                if level == "mandatory":
                    out["preferred"].pop(sid, None)
                    out["mentioned"].pop(sid, None)
                    out["mandatory"][sid] = q
                elif level == "preferred" and sid not in out["preferred"]:
                    out["mentioned"].pop(sid, None)
                    out["preferred"][sid] = q
                elif level == "mentioned" and sid not in out["preferred"]:
                    out["mentioned"].setdefault(sid, q)
    return out


# ---------------------------------------------------------------- experience

NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "twelve": 12, "fifteen": 15}
_N = r"(\d{1,2}|" + "|".join(NUM_WORDS) + r")"
YEARS = re.compile(_N + r"\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*" + _N + r"\s*)?\+?\s*(?:years?|yrs?)\b(?:\s*of)?", re.I)
EXPERIENCE_WORD = re.compile(r"experience|exp\.|background(?!\s+(?:check|screening|investigation))|working with|hands-on", re.I)
NOT_EXPERIENCE = re.compile(r"^\s*(?:old|of age|or older|thereafter|ago|in a row|of service|warranty)\b", re.I)


def _num(s: str | None) -> int | None:
    if s is None:
        return None
    return int(s) if s.isdigit() else NUM_WORDS.get(s.lower())


def experience(text: str, known: list[str] | None = None) -> tuple[dict | None, dict[str, dict]]:
    """(total {min, max, evidence} or None, {skill_id: {min, evidence}}).
    known = skill ids already found in the whole JD (so "5 years Apex" counts without "Salesforce" on the same line)."""
    known = known or []

    def skills_in(fragment: str) -> list[str]:
        return [sid for sid in known if ontology.match_skill(sid, fragment)]

    total = None
    per_skill: dict[str, dict] = {}
    for line in text.split("\n"):
        matches = list(YEARS.finditer(line))
        for i, m in enumerate(matches):
            lo, hi = _num(m.group(1)), _num(m.group(2))
            if lo is None or lo > 30 or (hi is not None and hi > 40):
                continue
            if NOT_EXPERIENCE.match(line[m.end():]) or re.search(r"\bevery\s*$", line[:m.start()], re.I):
                continue
            stop = matches[i + 1].start() if i + 1 < len(matches) else m.end() + 80
            tail = line[m.end(): min(stop, m.end() + 80)]
            q = _quote(line, m.start(), m.end())
            clause = re.split(r"[.;]\s|[.;]$", tail)[0][:80]  # up to the next years match, sentence end or 80 chars
            skills_here = skills_in(clause)  # "4+ years of ServiceNow Discovery and Service Mapping": every skill named
            if not skills_here and not EXPERIENCE_WORD.search(line):
                continue
            if not skills_here:
                skills_here = skills_in(tail) if EXPERIENCE_WORD.search(tail) else []
            if skills_here:
                for sid in skills_here:
                    per_skill.setdefault(sid, {"min": lo, "max": hi, "evidence": q})
            elif total is None:
                total = {"min": lo, "max": hi, "evidence": q}
    return total, per_skill


# ---------------------------------------------------------------- work model, engagement, restrictions

REMOTE = re.compile(r"\b(?:fully remote|100% remote|remote[- ]first|work from (?:home|anywhere)|this (?:role|position|job) is (?:fully )?remote|"
                    r"remote\s*(?:\((?!e\.?g)|-|–|,|/|$)|remote (?:role|position|job|opportunity|work|working|friendly|only|option|eligible|ok|based)|"
                    r"work(?:ing)? remotely|telework\w*|telecommut\w*|\bwfh\b|home[- ]based (?:role|position|job))|"
                    r"\(remote\)|^remote\b", re.I | re.M)
# "hybrid" is the work model only next to a work word (Kratika, 26 Nov: a yes-list instead of a no-list): "hybrid
# work / working / role / position / schedule / arrangement / environment / model of working", "this role is hybrid",
# "a hybrid of remote and office", "N days a week in the office", or as a label ("Austin, TX (Hybrid)", "Hybrid - 3 days",
# "Work type: Hybrid", a line that starts with "Hybrid"). Never "hybrid cloud / monolith / transformation / Kanban".
_NOT = r"(?<!kein )(?<!keine )(?<!\bno )(?<!\bnot )(?<!non-)"
HYBRID = re.compile(
    _NOT + r"\bhybrid[\s-]+(?:work(?:ing)?|role|position|job|schedule|office|arrangements?|environment|set-?up|policy|basis|"
    r"opportunit\w*|location|remote|in-office|team ?member|employee|week|days?|setting|capacity|model of work\w*|"
    r"(?:work(?:ing)? )?model)\b|\s[-–]\s*hybrid\s*$|"
    r"\b(?:role|position|job|opportunity) (?:is|are|will be|is currently) (?:a |fully |currently |considered |categorized as )?"
    r"hybrid\b|(?:[,|\u2022]\s*)hybrid\s*(?:[.)|\u2022]|$)|"
    r"\bhybrid (?:of|between) (?:remote|home|office|on-?site|in-office)\b|"
    r"\(\s*hybrid\s*\)|^\s*hybrid\b(?!\s+(?:cloud|and|or|,))|\bhybrid\s*[-–:]\s*(?:\d|one|two|three|four)\b|"
    r"\b(?:location|work(?:place)? (?:type|model|arrangement|style|mode)|workplace|arrangement|type)\s*[:\-]\s*(?:[\w .]+,\s*)?hybrid\b|"
    r"\b(?:\d|one|two|three|four)\s*(?:-\s*\d\s*)?days? (?:a|per) week (?:in|at) (?:the |our |a |an )?(?:[\w-]+\s+)?office|"
    r"\bin[- ]office days\b|\b(?:in|to) (?:the )?office (?:\w+\s+)?(?:one|two|three|four|\d) (?:days?|times?) (?:a|per) week|"
    r"\breport to the office (?:one|two|three|four|\d) times? (?:a|per) week|\bremote[- ]tagen?\b", re.I | re.M)
# Strong on-site words go first: "100% onsite and cannot accommodate telecommute work", "(no remote work)".
ONSITE_STRONG = re.compile(r"\b(?:100%|fully|entirely|completely|five days(?: a week)?|5 days(?: a week)?) (?:on[- ]?site|in[- ]office|"
                           r"in the office|in person)\b|\bno remote\b|\bnot (?:a )?remote\b|\bnot eligible for remote|"
                           r"cannot accommodate (?:remote|telecommut\w*|telework)|\bwithout remote\b|\bremote work is not\b|"
                           r"\bnon-remote\b|\bno (?:telework|telecommut\w*|work from home)\b|"
                           r"\bremote[\w\s]{0,30}?\b(?:is|are) not (?:an option|available|possible|offered)", re.I)
# a work-model word in a sentence that says it is not offered is no value ("Hybrid work arrangements are not available")
WM_NEGATED = re.compile(r"\b(?:is|are) not (?:an option|available|possible|offered|supported|eligible)|\bnot (?:available|offered)\b|"
                        r"\bunavailable\b|\bcannot be (?:offered|accommodated)", re.I)
# Explicit fully-remote wording wins over a hybrid option for some candidates ("100% remote, with an opportunity to work
# a hybrid schedule near Chicago").
REMOTE_STRONG = re.compile(r"\b(?:100\s?% remote|fully remote|remote[- ]first|(?:expected to|will) be (?:fully )?remote)\b|"
                           # Kratika, 26 Nov: "Remote or Hybrid" = remote (hybrid would make Agent 3 say Restricted)
                           r"\bremote\s*(?:or|/|and|&|,)\s*hybrid\b|\bhybrid\s*(?:or|/|and|&|,)\s*remote\b", re.I)
# Plain "on-site" is often not the work model ("occasionally on-site", "interviews in person", "day-one onsite training",
# "on-site presence may change"): only when it describes the role.
ONSITE = re.compile(r"\b(?:on[- ]?site|in[- ]office|in-person|in person|office[- ]based)\s+(?:role|position|job|work|working|only|"
                    r"requirement|required|presence (?:is )?required|5 days|five days|full[- ]time|daily|every day|basis)\b|"
                    r"\b(?:role|position|job) (?:is|will be) (?:100% |fully )?(?:on[- ]?site|in[- ]office|in person|office[- ]based)\b|"
                    r"\bwork(?:ing)? (?:on[- ]?site|in[- ]office|in person|from (?:our|the) office)\b|"
                    r"\b(?:must|required to|expected to|will) (?:be |work |report )?(?:on[- ]?site|in[- ]office|in (?:the|our) office)\b|"
                    r"(?<!occasionally )(?<!sometimes )(?<!periodically )(?<!partially )(?<!occasional )\bon[- ]?site\s*(?:[.;(\-–,/)]|$)|\(on[- ]?site\)|^on[- ]?site\s*(?:$|[.,;|(]|-\s)|\boffice-based\b", re.I | re.M)
# rules-24 (Kratika, 1 Dec): "Onsite in Austin, TX", "On-site at our Dallas office" = the role's place (a capitalised place
# or an office word after in / at). Checked last, and never in a sentence about visits, interviews or training.
ONSITE_PLACE = re.compile(r"\b(?:on[- ]?site|in[- ]office)\s+(?:in|at)\s+(?:(?-i:[A-Z])[\w.'-]+|(?:our|the|an?)\s+(?:[\w-]+\s+){0,2}"
                          r"(?:office|offices|location|facility|campus|site|hq|headquarters|hospital|clinic|plant|warehouse|store)\b)",
                          re.I)
ONSITE_VISIT = re.compile(r"\b(?:occasional\w*|sometimes|periodic\w*|as needed|when needed|if needed|in case of|interviews?|"
                          r"training|orientation|onboarding|visits?|travel\w*|events?|meetings?|may be|might be|could be)\b", re.I)
# A perk sentence about the company's general flexibility is not this job's model ("We offer flexible working hours with
# hybrid working models", "Unlimited PTO ... and a flexible hybrid work model").
WM_PERKS = re.compile(r"\b(?:we offer|enjoy|benefits?|perks?|unlimited pto|paid time off|pto|holidays|wellness|we're hiring for a mix|"
                      r"many (?:positions|roles)|certain roles|subject to change|for (?:onsite|on-site|hybrid|remote) (?:and|or) "
                      r"(?:onsite|on-site|hybrid|remote) roles|(?:that|this) might mean|office space|quarterly|offsites?|"
                      r"get together|flexible work (?:arrangements|culture)|work culture|outsourced|onshore|offshore|delivery models|"
                      r"if this (?:role|position) is|regardless of|designated as|workforce models?|employment matters|advise on|familiarity with|experience (?:[\w-]+ ){0,3}(?:working|collaborating|operating) remotely|years (?:of )?(?:[\w-]+ ){0,3}remote experience|for (?:our )?(?:remote|hybrid|onsite)(?: and (?:remote|hybrid|onsite))? "
                      r"(?:roles?|positions?|employees))\b", re.I)
# Structured location / tags text ("Remote - US", "Bangalore (Hybrid)", "Austin, TX - On-site"): looser words are safe here.
LOC_REMOTE = re.compile(r"\b(?:remote|anywhere|wfh|work from home|telecommut\w*|home[- ]based|virtual|distributed)\b", re.I)
LOC_HYBRID = re.compile(r"\b(?:hybrid|flex(?:ible)? (?:location|work))\b", re.I)
LOC_ONSITE = re.compile(r"\b(?:on[- ]?site|in[- ]office|office[- ]based|in person)\b", re.I)
REMOTE_ONLY_BOARDS = {"remoteok", "weworkremotely", "jobicy", "himalayas", "workingnomads"}

ANYWHERE = re.compile(r"\b(?:anywhere in the world|work from anywhere|remote[- ]?(?:-|,)?\s*(?:worldwide|global|anywhere)|"
                      r"worldwide|globally remote|any country|any location)\b", re.I)
INDIA_OK = re.compile(r"\b(?:including india|india (?:is )?(?:ok|accepted|welcome)|candidates? (?:from|in|based in) india|"
                      r"\bindia\b(?: or |, )|apac|asia)\b", re.I)
# "privacy laws in APAC region": not where this job can be done
# Only legal / privacy text is skipped here; "anywhere where we have a presence / offices" is passed on, Agent 3 judges it.
COUNTRY_SKIP = re.compile(r"\b(?:laws?|regulations?|regulatory|compliance|privacy|gdpr|data protection)\b", re.I)
COUNTRY_ONLY = re.compile(r"\b(?:remote\s*[-–(,]?\s*)?(us|u\.s\.|usa|united states|canada|uk|united kingdom|europe|eu|emea|latam|"
                          r"mexico|germany|india|australia)\s*(?:only|based only|residents only)\b|"
                          r"\b(?:must (?:be )?(?:located|based|reside|live) in|open (?:only )?to candidates in|only (?:open to|hiring in))\s+(?:the\s+)?"
                          r"([A-Z][A-Za-z .]{1,40}?)(?=[,.;)\n]| and | or |$)", re.I)

ENGAGEMENT: list[tuple[str, re.Pattern]] = [
    ("contract_to_hire", re.compile(r"contract[- ]to[- ](?:hire|perm)|\bc2h\b|temp[- ]to[- ]perm|right[- ]to[- ]hire", re.I)),
    ("freelance", re.compile(
        r"\bfreelance(?:r)?\s+(?:role|position|basis|opportunit\w*|contract|consultant|project|work|engagement|assignment|"
        r"possible|mogelijk|welcome)s?\b|\b(?:independent contractors?|freelancers?|1099 contractors?)\s+(?:[\w-]+\s+){0,2}(?:are\s+)?welcome\b|\bas an? freelancer\b|\(freelance\)|^freelance\b|\bseeking freelancers\b|"
        r"\b(?:as an?|this is an?|(?:\d+%|fully) remote) independent contractor\b|(?:^|[|\u2022]\s*)independent contractor\s*(?=[|\u2022\n]|$)|"
        r"\bindependent contractor\s+(?:role|position|opportunit\w*|basis|agreement|status|relationship)|"
        r"\b1099\s+(?:contract|contractor|position|role|basis|only)\b(?!s? (?:and|or) [\w-]+ (?:arrangements )?will not)|"
        r"\bon a 1099\b|\b(?:w-?2|c2c) or 1099\b|\b1099 or (?:w-?2|c2c)\b", re.I | re.M)),
    # "contract" counts only where it names the job type (26 Nov, eval-auto): "contract role", "6 month contract",
    # "on a contract basis", "Employment type: Contract", "Contract: 12 months", "W2 contract", "C2C". Not business text
    # ("contract records / execution / analysis", "scope of the contract", "contractor engineers", "Contract type: Permanent").
    ("contract", re.compile(
        r"(?<!non-)(?<!non )\bcontract(?:[- ]based)?\s+(?:role|position|job|assignment|opportunity|opening|basis|engagement|work|"
        r"consultant|consulting|developer|engineer|employee|worker|recruiter|tester)s?\b|"
        r"\b(?:on|as|via|through|under)\s+an?\s+(?:[\w-]+\s+){0,2}contract\b(?!\s*(?:type|management|review|law|specialist|"
        r"manager|administrator|analyst|resource|officer|negotiator|coordinator|attorney|lead|director|compliance))|"
        r"\bthis (?:is|will be) an? (?:[\w-]+\s+){0,3}contract\b|"
        r"\b(?:long|short)[- ]term contract\b(?!\s+(?:value|revenue|agreements?|negotiat\w*|management|pricing))|\btemporary contract\b|\bfixed[- ]term (?:contract|role|position|employment)\b|"
        r"\b\d{1,2}\s*(?:\+\s*)?[- ]?(?:months?|mos?|weeks?|years?)\s*(?:[\w-]+\s+)?contract\b|"
        r"\bcontract\s*(?:duration|length|term|period)\s*[:\-]?\s*\d|\bcontract\s*[:\-]\s*\d|"
        r"\b(?:employment|job|position|work|engagement|role|hire|contract)\s*type\s*[:\-]\s*(?:contract(?:or)?|temporary|fixed[- ]term)\b|"
        r"\bcontract(?:or)?\s+(?:with|for)\s+(?:a\s+)?(?:possible|potential|option|likely)\b|"
        r"\bas an? contractor\b|\bcontractor (?:role|position|opportunity|assignment|basis)\b|"
        r"\bc2c\b|corp[- ]to[- ]corp|\bw-?2 contract|\bcontract (?:on )?w-?2\b|\bconsulting engagement\b(?!\s+(?:management|manager|lead|leadership|experience|delivery))|"
        r"\b\d{1,2}\s*(?:\+\s*)?(?:months?|mos?)\b.{0,20}\b(?:contract|assignment)\b|"
        # the word alone as a label: a line or sentence that is just "Contract." / "Contractor"
        r"(?:^|(?<=[.!?|\u2022]\s))\s*contract(?:or)?\s*(?=[.!?|\n]|$)", re.I | re.M)),
    ("internship", re.compile(r"(?<!non-)(?<!non )\binternship\b|(?<!uns )(?<!non-)\bintern\b(?!\s+(?:und|oder)\b)|^stage\b|\bstagiaire|"
                              r"\balternan(?:ce|t)\b|werkstudent|working student|\bpraktikum\b|\bpraktikant(?:in|innen|en)?\b|"
                              r"\bapprenti(?:ce|ceship|s?)\b|"
                              r"\baprendiz\b|\bplacement\b(?= .{0,30}\b(?:months?|year|summer)\b)", re.I)),
    ("part_time", re.compile(r"\bpart[-_ ]?time\b", re.I)),
    # weak contract words come after part-time ("Seasonal associate, part-time" is part-time); "seasonal" only for the
    # job itself, not "seasonal ads / merchandise / critiques"
    # Kratika, 26 Nov: "seasonal" gives no engagement from the JD (UPS seasonal drivers are part-time in the ATS)
    ("contract", re.compile(r"\btemporary (?:role|position|job|assignment|employee|work)\b", re.I | re.M)),
    ("permanent", re.compile(r"\bfull[-_ ]?time\b|(?<!contrat )\bpermanent\b|\bfte\b|\bdirect hire\b|\bw-?2 employee", re.I)),
]
# The source's own employment type / tags ("FULL_TIME", "Regular", "Temporary", "Contractor"): mapped, source "api".
EMPLOYMENT_FIELD: list[tuple[str, re.Pattern]] = [
    ("contract_to_hire", re.compile(r"contract to (?:hire|perm)|temp to perm|\bc2h\b", re.I)),
    ("internship", re.compile(r"\bintern(?:ship)?\b|\bco ?op\b|apprentice", re.I)),
    ("part_time", re.compile(r"\bpart ?time\b", re.I)),
    ("freelance", re.compile(r"\bfreelanc|independent contractor|\b1099\b", re.I)),
    ("contract", re.compile(r"\bcontract(?:or)?\b|\btemporary\b|\btemp\b|fixed ?term|\bseasonal\b|\bc2c\b", re.I)),
    ("permanent", re.compile(r"\bfull ?time\b|\bfulltime\b|\bpermanent\b|\bregular\b|\bfte\b|direct hire|\bsalaried\b", re.I)),
]
SENIORITY_NUMBER = re.compile(r"\b(?:engineer|developer|analyst|consultant|administrator|specialist|scientist|programmer|architect|tester)"
                              r"\s*[-,]?\s*(1|2|3|4)\b", re.I)
SENIORITY_IN_JD = re.compile(r"\bposition\s*:\s*(junior|senior|entry|mid)\b|\b(entry)[- ]level\s*[:(]|"
                             r"\bthis is an? (entry|junior|mid|senior)[- ]level\b|"
                             r"\b(entry|junior|mid|senior)[- ]level (?:role|position|opportunity|candidate|engineer|developer|analyst|consultant)\b|"
                             r"\b(new grad(?:uate)?s?|recent graduates?|graduate program)\b", re.I)
API_ENGAGEMENT = {"full_time": "permanent", "contract": "contract", "contract_to_hire": "contract_to_hire",
                  "part_time": "part_time", "internship": "internship"}

RESTRICTIONS: dict[str, re.Pattern] = {
    "us_citizenship": re.compile(r"\bu\.?s\.? citizen(?:ship)?s?\b|\bmust be (?:a )?(?:united states|us) citizen|citizens? only\b", re.I),
    "green_card_or_citizen": re.compile(r"\bgreen card\b|\bgc holders?\b|\b(?:usc|gc)\s*/\s*(?:gc|usc)\b|permanent residents?\b", re.I),
    "work_authorization": re.compile(r"authori[sz]ed to work in (?:the )?(?:u\.?s\.?|united states|us|canada|uk|united kingdom)|"
                                     r"work authori[sz]ation|right to work in", re.I),
    "no_sponsorship": re.compile(r"(?:no|not|unable to|cannot|can't|will not|won't|do not|does not) (?:\w+ )?(?:offer |provide )?(?:visa )?sponsor|"
                                 r"without (?:the need for )?(?:visa )?sponsorship|sponsorship (?:is )?not (?:available|offered)", re.I),
    "security_clearance": re.compile(r"security clearance|\bclearance (?:is )?required|active (?:secret|top secret|ts|clearance)|\bts/sci\b|"
                                     r"\btop secret\b|\bsecret clearance\b|public trust|\bdod clearance", re.I),
    "w2_only": re.compile(r"\bw-?2 only\b|\bonly w-?2\b|\bw-?2 candidates only|\bno c2c\b.{0,20}\bw-?2", re.I),
    "no_c2c": re.compile(r"\bno c2c\b|\bno corp[- ]to[- ]corp\b|\bc2c (?:is )?not (?:accepted|allowed|available)|not (?:open to|accepting) c2c", re.I),
    "no_agencies": re.compile(r"\bno (?:agencies|third[- ]part(?:y|ies)|recruiters|staffing (?:agencies|firms)|vendors)\b|"
                              r"not (?:accepting|working with) (?:agencies|third[- ]part(?:y|ies)|recruiters|vendors)|principals only|"
                              r"unsolicited (?:resumes|candidates) from (?:agencies|recruiters)", re.I),
    "local_only": re.compile(r"\blocals? only\b|\blocal candidates only\b|must be local\b|only local candidates", re.I),
    "onsite_required": re.compile(r"\b(?:on[- ]?site|in[- ]office) (?:is )?(?:required|mandatory)\b|\b\d\s*days? (?:a|per) week (?:on[- ]?site|in (?:the )?office)\b", re.I),
}
# Contracting terms that are open (not restrictions): stored apart so Agent 3 can read both sides.
OPENNESS: dict[str, re.Pattern] = {
    "c2c_accepted": re.compile(r"\bc2c (?:is )?(?:ok|okay|accepted|allowed|available|fine)\b|corp[- ]to[- ]corp (?:is )?(?:ok|accepted|allowed)|"
                               r"\b(?:w-?2|1099)\s*/\s*c2c\b|\bc2c\s*/\s*(?:w-?2|1099)\b|\b(?<!no )(?:on|via|through)\s+c2c\b", re.I),
    "vendors_welcome": re.compile(r"(?:vendors?|partners?|agencies) (?:are )?welcome|offshore (?:delivery )?partners?|"
                                  r"implementation partners? (?:welcome|accepted)|subcontract", re.I),
    "india_mentioned": re.compile(r"\bindia\b", re.I),
}


def restrictions(text: str) -> tuple[dict[str, dict], dict[str, dict]]:
    """Restrictions / openness, skipping EEO / E-Verify / privacy / arrest-record sentences (26 Nov, eval-auto)."""
    found, open_terms = {}, {}
    for key, pat in RESTRICTIONS.items():
        m, q = _first_real(pat, text, keep=RESTRICTION_KEEP)
        if m:
            found[key] = {"value": True, "source": "rule", "evidence": q}
    for key, pat in OPENNESS.items():
        m, q = _first_real(pat, text)
        if m:
            open_terms[key] = {"value": True, "source": "rule", "evidence": q}
    return found, open_terms


# ---------------------------------------------------------------- commercial, timeline, capacity

MONEY = r"(?:[$£€]|usd|inr|cad|gbp|eur)\s?(\d{1,3}(?:,\d{3})*(?:\.\d+)?)\s?(k)?"
# Rates (rules-20, Kratika 26 Nov): the second amount may skip the currency ("$60-70/hr", "USD 60-70 per hour") and the
# first may carry its own unit ("$60/hr - $70/hr"); "$60-80k" puts the k on the second amount only.
# rules-21 (currency): "CAD $80,000", "NZD $160,000", "C$" / "CA$" / "A$" / "AU$" / "S$" / "NZ$" / "HK$" / "US$" / "R$",
# "₹" and INR; a code after the amount ("₹1500000-2600000 INR/annually") wins; numbers may have no commas or Indian
# grouping ("12,50,000"). A bare "$" takes the job country's dollar (DOLLAR_BY_COUNTRY), else USD.
_CODES = r"usd|inr|cad|gbp|eur|aud|nzd|sgd|hkd"
_CUR = r"(?:(?:" + _CODES + r")\s?\$|\b(?:us|ca|au|nz|hk|c|a|s|r)\$|[$£€₹]|\b(?:" + _CODES + r")(?=\s?\d))"
_NUM = r"(?:\d{1,2}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_UNIT = r"(?:hourly|hour|hr|h|daily|day|weekly|week|monthly|month|yearly|year|yr|annum|annually)"
# rules-23 (unparsed-money report, 30 Nov): "$45 USD hourly", "$4,500 gross per month", "$25 pre-tax per hour"
_GROSS = r"(?:(?:gross|pre-?tax|before tax(?:es)?)\s*)?"
# rules-24: a unit glued to the next word when HTML lost a line break ("$30.00 per hourWeekly Bonus",
# "$1,200 – $1,500 per weekPay Structure"): the unit may end before a capital letter as well as at a word boundary
_UNIT_END = r"(?:\b|(?=(?-i:[A-Z])))"
RATE = re.compile(r"(?P<cur>" + _CUR + r")\s?(?P<lo>" + _NUM + r")\s?(?P<lok>k)?"
                  r"(?:\s*" + _GROSS + r"(?:/|per\s*|an?\s+)\s*(?P<p1>" + _UNIT + r")" + _UNIT_END + r")?"
                  r"(?:\s*(?:-|–|to)\s*(?P<hicur>" + _CUR + r")?\s?(?P<hi>" + _NUM + r")\s?(?P<hik>k)?)?"
                  r"(?:\s?(?P<code>" + _CODES + r")\b)?"
                  r"(?:\s*" + _GROSS + r"(?:/|per\s*|an?\s*)?\s*(?P<p2>" + _UNIT + r")" + _UNIT_END + r")?", re.I)
# rules-24: a labelled amount with no unit ("Pay Rate: $16.50", "Compensation: $35 - $50", "Pay Range: $42.5",
# "Estimated Min Rate: $50.00") is an hourly rate when it is between HOURLY_GUESS (7-300) and has no "k": a pay
# label right before it, on the same line. Perks are checked with the full perk list ("Compensation: $250 referral
# bonus" stays a perk). Amounts of 20,000+ with no unit were already read as yearly (rules-20).
# Not after "Salary:" (Kratika, 1 Dec): a salary written without a unit is mostly a year or a month, or a lost "k"
# ("Salary: $120" for $120k); a wrong hourly rate is worse than none.
PAY_LABEL = re.compile(r"\b(?:pay|rate|wages?|compensation)(?:\s+(?:rate|range))?\s*:\s*$", re.I)
HOURLY_GUESS = (7.0, 300.0)
NOT_HOURLY_AFTER = re.compile(r"\s*(?:cpm|cents?\b|per\s+(?:mile|load|stop|piece|unit|visit|shift|delivery)|/\s*(?:mile|load|stop))",
                              re.I)  # trucking / piece pay is not an hourly rate
# rules-22: an amount with only a code after it ("Salary:2,000,000 - 2,500,000 INR/year (DOE)"); needs the unit
CODE_AFTER = re.compile(r"(?<![\w$£€₹.,])(?P<lo>" + _NUM + r")(?:\s*(?:-|–|to)\s*(?P<hi>" + _NUM + r"))?"
                        r"\s?(?P<code>" + _CODES + r")\b\s*" + _GROSS + r"(?:/|per\s*|an?\s*)?\s*(?P<p2>" + _UNIT + r")\b", re.I)
# rules-24 (Kratika, 1 Dec): Italian salaries are yearly gross in euro: "RAL 35.000 €", "RAL: 30.000-35.000",
# "Retribuzione annua lorda da € 30.000 a € 40.000", "tra 30.000 e 35.000 euro lordi annui", "RAL 30-35k".
# Only on a line that says RAL / annua lorda / lordi annui; amounts need the dot thousands ("35.000") or a k, so a
# paint colour ("RAL 9010") never matches. 10,000-300,000 only.
IT_MARKER = re.compile(r"\b(?-i:RAL)\b|\bretribuzione annua\b|\bannu[oa]\s+lord[oa]\b|\blord[oai]\s+annu[oi]\b", re.I)
IT_AMOUNT = re.compile(r"(?<![\w.,])(?:€\s?)?(?P<n>\d{1,3}(?:\.\d{3})+|\d{2,3}(?:[.,]\d)?\s?(?P<k>[kK])\b|\d{2,3}(?=\s?(?:-|–|a|e)\s?\d{2,3}(?:[.,]\d)?\s?[kK]\b))")
DOLLAR_BY_COUNTRY = {"Canada": "CAD", "Australia": "AUD", "New Zealand": "NZD", "Singapore": "SGD", "Hong Kong": "HKD"}
_CUR_NAMES = {"usd": "USD", "us": "USD", "cad": "CAD", "ca": "CAD", "c": "CAD", "aud": "AUD", "au": "AUD", "a": "AUD",
              "nzd": "NZD", "nz": "NZD", "sgd": "SGD", "s": "SGD", "hkd": "HKD", "hk": "HKD", "r": "BRL", "inr": "INR",
              "₹": "INR", "£": "GBP", "gbp": "GBP", "€": "EUR", "eur": "EUR"}
# Indian salaries (rules-21): "₹25–28 LPA", "7.80 LPA to 9 LPA", "Upto 12 LPA", "INR 4.2–5.4 LPA", "$40-56 LPA" = lakh a year.
# "lakh" / "crore" only with a year word and a pay word on the same line: in JDs they are mostly insurance, quotas,
# revenue and funding ("Health Insurance of up to 7 lacs", "INR 800 Cr", "quota of ₹50 lakh").
LAKH = re.compile(r"(?<![\w.])(?:(?:₹|\binr\b|\$)\s?)?(?P<lo>\d{1,3}(?:\.\d+)?)\s*(?:lpa|lakhs?|lacs?)?\s*"
                  r"(?:(?:-|–|to)\s*(?:₹|inr\s?)?(?P<hi>\d{1,3}(?:\.\d+)?)\s*)?"
                  r"(?P<unit>lpa|lakhs?|lacs?|crores?|cr)\b"
                  r"(?P<per>\s*(?:per annum|p\.?\s?a\b\.?|annually|a year|per year|/\s?(?:year|annum)))?", re.I)
# A yearly amount after one of these on the same line is not the salary ("Health Insurance ... up to $30,000 per year",
# "Life Insurance - covering 2 times your salary, up to $200k", "quota of $1.2M", "revenue of $50,000").
NOT_PAY_BEFORE = re.compile(r"\b(?:insurance|coverage|covering|quota|revenue|turnover|funding|raised|valuation|arr)\b", re.I)
EURO_THOUSANDS = re.compile(r"\d{1,3}\.\d{3}")
PAY_WORD = re.compile(r"\b(?:salary|ctc|compensation|pay|package|remuneration)\b", re.I)
# "6 month contract", "12-month assignment", "1 year contract", "Duration: 6 months"; not "5+ years of experience in contract ..."
DURATION = re.compile(r"\b(\d{1,2})\s*(?:\+\s*)?[- ]?(months?|mos?|weeks?)\b(?!\s+of\b)(?:[^.\n]{0,25})?\b(?:contract|assignment|project|engagement|duration|extension)\b(?!\s+experience)|"
                      r"\b(\d{1,2})[- ](years?)[- ](?:contract|assignment|engagement)\b|"
                      r"\bduration\s*[:\-]\s*(\d{1,2})\s*(months?|weeks?|years?)", re.I)
START = re.compile(r"\b(?:immediate(?:ly)? start|start(?:ing)? (?:asap|immediately)|asap start|start date\s*[:\-]\s*[^\n.;]{3,30}|"
                   r"available to start (?:immediately|asap))", re.I)
POSITIONS = re.compile(r"\b(?:hiring|seeking|looking for|need|openings? for|recruiting)\s+(\d{1,2}|" + "|".join(NUM_WORDS) +
                       r")\s+(?:\w+\s+){0,3}?(?:positions?|openings?|roles?|resources?|consultants?|developers?|engineers?|candidates?|people|testers?|analysts?)\b|"
                       r"\b(\d{1,2}|" + "|".join(NUM_WORDS) + r")\s+(?:open\s+)?(?:positions|openings|vacancies|headcount)\b|"
                       r"\b(?:positions|openings|headcount)\s*[:\-]\s*(\d{1,2})\b", re.I)
REQUISITION = re.compile(
    r"\b(?:req(?:uisition)?|job|posting|position)\s*(?:id|#|no\.?|number|code|ref(?:erence)?)\s*[:#]?\s*([A-Z0-9][A-Z0-9_-]{2,24})\b", re.I)
MULTI_LOCATION = re.compile(
    r"\b(?:multiple|various|several|many) (?:us )?(?:locations|offices|cities|sites)\b|any of (?:the following|our|these) (?:locations|offices|cities)|"
    r"\blocations?\s*:\s*[A-Z][^\n]{2,80}(?:;|\bor\b|,[^\n]{2,40},)|open to (?:candidates|applicants) in (?:any of )?(?:our )?(?:offices|locations)", re.I)
MULTIPLE = re.compile(r"\bmultiple (?:positions|openings|roles|resources|hires)\b|\bseveral (?:positions|openings)\b", re.I)

PERIOD = {"hour": "hour", "hr": "hour", "h": "hour", "day": "day", "week": "week", "month": "month", "year": "year", "yr": "year",
          "annum": "year", "annually": "year", "hourly": "hour", "daily": "day", "weekly": "week", "monthly": "month",
          "yearly": "year"}


def _money(v: str | None, k: str | None) -> float | None:
    if v is None:
        return None
    n = float(v.replace(",", ""))
    return n * 1000 if k and n < 1000 else n  # "$180,000k" (a typo in a JD) is 180,000, not 180 million


def text_simhash(text: str) -> str | None:
    """64-bit SimHash of the JD's 3-word shingles (hex). Two JDs that differ in a few words are a few bits apart.
    None for JDs under 200 characters: too short to tell templates from real copies."""
    import hashlib

    words = re.findall(r"[a-z0-9]+", text.lower())[:800]
    if len(" ".join(words)) < 200:
        return None
    bits = "".join(format(int.from_bytes(hashlib.blake2b(" ".join(words[i:i + 3]).encode(), digest_size=8).digest(), "big"), "064b")
                   for i in range(len(words) - 2))
    n = len(words) - 2
    # column b of the 64-character rows = bit (63 - b) of every shingle hash; a bit is set when most shingles set it
    value = 0
    for b in range(64):
        if 2 * bits[b::64].count("1") > n:
            value |= 1 << (63 - b)
    return f"{value:016x}"


# An amount right next to one of these words is a perk, not the pay rate ("$2,500/year travel stipend",
# "sign-on bonus of $5,000/year"). "$60/hr plus annual bonus" is still a rate: plus / and / with break the link.
# Same line only: a "- Bonus eligible" line under "Salary: $70,000 - $80,000" does not touch the salary.
# Hourly / daily amounts (Kratika, 27 Nov): only stipend / allowance / per diem / reimbursement / tuition make them a
# perk; "$45/hr relocation assistance available", "$70/hr DOE referral bonus program" stay rates.
_PERK_PAY = r"stipends?|allowances?|reimburse\w*|per diem|tuition"
_PERK_ALL = _PERK_PAY + r"|bonus(?:es)?|relocation|sign[- ]?on|referral"


def _perk_after(words: str) -> re.Pattern:
    return re.compile(r"[ \t)]*(?!(?:plus|and|with|or)\b)(?:[a-z][a-z-]*[ \t]+)?(?:" + words + r")\b", re.I)


def _perk_before(words: str) -> re.Pattern:
    # up to 2 words between ("bonus opportunities of up to $12,000"), never a pay word ("bonus eligible, Salary: ...")
    return re.compile(r"(?:" + words + r")(?:[ \t]+(?!(?:salary|pay|base|compensation|rate|wage)\b)[a-z-]+){0,2}"
                      r"(?:[ \t]*(?:of|up to|worth|:|-|\())*[ \t]*\Z", re.I)  # same line only


PERK_AFTER, PERK_BEFORE = _perk_after(_PERK_ALL), _perk_before(_PERK_ALL)
PERK_AFTER_HOURLY, PERK_BEFORE_HOURLY = _perk_after(_PERK_PAY), _perk_before(_PERK_PAY)  # hour / day amounts

# A number followed by one of these is a duration ("40 hours per week", "6 months"), never the top of a rate range
HOURS_AFTER = re.compile(r"\s*(?:hours|hrs|days|weeks|months|years|yrs)\b", re.I)


def _currency(m, country: str | None) -> str | None:
    if m.group("code"):
        return m.group("code").upper()
    cur = m.group("cur").lower()
    name = _CUR_NAMES.get(re.sub(r"[\s$]", "", cur))
    if name:
        return name
    return DOLLAR_BY_COUNTRY.get(country or "", "USD") if "$" in cur else None


def _lakh_from_text(text: str):
    """(start, rate) for the first Indian lakh / crore salary, or None."""
    for m in LAKH.finditer(text):
        unit = m.group("unit").lower()
        line = text[text.rfind("\n", 0, m.start()) + 1:(text.find("\n", m.end()) + 1 or len(text) + 1) - 1]
        if unit != "lpa" and not (m.group("per") and PAY_WORD.search(line)):
            continue
        mult = 10_000_000 if unit.startswith("cr") else 100_000
        lo = float(m.group("lo")) * mult
        hi = float(m.group("hi")) * mult if m.group("hi") else None
        if lo < 50_000 or (hi is not None and hi < lo):
            continue
        return m.start(), {"min": lo, "max": hi, "currency": "INR", "period": "year", "evidence": _quote(text, m.start(), m.end())}
    return None


def _it_amount(m) -> float:
    n = m.group("n").replace(" ", "")
    if n[-1:] in "kK":
        return float(n[:-1].replace(",", ".")) * 1000
    if "." in n and len(n.split(".")[-1]) == 3:
        return float(n.replace(".", ""))
    return float(n) * 1000  # "RAL 30-35k": the first number shares the k


def _italian_from_text(text: str):
    """(start, rate) for the first Italian yearly gross salary (RAL / annua lorda), or None (rules-24)."""
    for marker in IT_MARKER.finditer(text):
        lo_line = text.rfind("\n", 0, marker.start()) + 1
        hi_line = text.find("\n", marker.end())
        line_end = len(text) if hi_line < 0 else hi_line
        amounts = [m for m in IT_AMOUNT.finditer(text, lo_line, line_end)]
        values = [(m, _it_amount(m)) for m in amounts]
        values = [(m, v) for m, v in values if 10_000 <= v <= 300_000]
        if not values:
            continue
        (m1, lo), rest = values[0], values[1:]
        hi = next((v for _, v in rest if v > lo), None)
        start = min(marker.start(), m1.start())
        end = max(marker.end(), (rest[0][0].end() if hi is not None else m1.end()))
        return start, {"min": lo, "max": hi, "currency": "EUR", "period": "year", "evidence": _quote(text, start, end)}
    return None


def _code_after_from_text(text: str):
    """(start, rate) for the first amount written with only a currency code after it, or None (rules-22)."""
    for m in CODE_AFTER.finditer(text):
        lo = float(m.group("lo").replace(",", ""))
        hi = float(m.group("hi").replace(",", "")) if m.group("hi") else None
        period = PERIOD.get(m.group("p2").lower())
        if lo < 5 or (hi is not None and hi < lo):
            continue
        after, before = (PERK_AFTER_HOURLY, PERK_BEFORE_HOURLY) if period in ("hour", "day") else (PERK_AFTER, PERK_BEFORE)
        if after.match(text, m.end("p2")) or before.search(text[max(0, m.start() - 60):m.start()]):
            continue
        return m.start(), {"min": lo, "max": hi, "currency": m.group("code").upper(), "period": period,
                           "evidence": _quote(text, m.start(), m.end())}
    return None


def commercial_from_text(text: str, country: str | None = None) -> dict | None:
    others = [x for x in (_lakh_from_text(text), _code_after_from_text(text), _italian_from_text(text)) if x]
    lakh = min(others, key=lambda x: x[0]) if others else None  # the earliest LPA / code-after rate
    for m in RATE.finditer(text):
        if lakh and lakh[0] <= m.start():
            break
        lo, hi = _money(m.group("lo"), m.group("lok")), _money(m.group("hi"), m.group("hik"))
        if hi is not None and m.group("p1") and not m.group("hicur") \
                and PERIOD.get((m.group("p2") or "").lower()) != PERIOD.get(m.group("p1").lower()):
            hi = None  # "$25/hr - 40 hours per week": first amount has its own unit, the second no currency and no
            #            same unit ("$25/hr-44/hr" stays a range)
        if hi is not None and HOURS_AFTER.match(text, m.end("hik") if m.group("hik") else m.end("hi")):
            hi = None  # "$25 - 40 hours per week": the second number counts hours / days / ..., not money
        if lo is not None and hi is not None:
            if m.group("hik") and not m.group("lok") and lo < 1000:  # "$60-80k"
                lo *= 1000
            if hi < lo:  # "$120,000 - 2026 budget": not a range
                hi = None
        period = PERIOD.get((m.group("p1") or m.group("p2") or "").lower())
        currency = _currency(m, country)
        if period == "year" and EURO_THOUSANDS.fullmatch(m.group("lo")) and not m.group("lok"):
            lo = float(m.group("lo").replace(".", ""))  # "EUR 34.000 per year" = 34,000 (dot as thousands separator)
            if m.group("hi") and EURO_THOUSANDS.fullmatch(m.group("hi")):
                hi = float(m.group("hi").replace(".", ""))
        if period is None and lo is not None and lo >= 20000:
            if lo >= 1_000_000 and currency != "INR":
                continue  # "We raised $1500000", "$1,000,000 revenue": no unit and too big for a salary (rules-21)
            period = "year"
        guessed = False
        if (period is None and lo is not None and not m.group("lok") and not m.group("hik")
                and HOURLY_GUESS[0] <= lo <= HOURLY_GUESS[1] and (hi is None or hi <= HOURLY_GUESS[1])):
            line = text[max(text.rfind("\n", 0, m.start()) + 1, m.start() - 40):m.start()]
            end = max(m.end(g) for g in ("lo", "hi") if m.group(g))
            if PAY_LABEL.search(line) and not NOT_HOURLY_AFTER.match(text, end):
                period, guessed = "hour", True  # "Pay Rate: $16.50"
        if period is None or lo is None or lo < 5:
            continue
        after, before = ((PERK_AFTER_HOURLY, PERK_BEFORE_HOURLY) if period in ("hour", "day") and not guessed
                         else (PERK_AFTER, PERK_BEFORE))
        end = max(m.end(g) for g in ("lo", "lok", "p1", "hi", "hik", "p2") if m.group(g))  # not a trailing "per " / line break
        if after.match(text, end) or before.search(text[max(0, m.start() - 60):m.start()]):
            continue  # "$2,500/year travel stipend", "bonus opportunities of up to $12,000 annually": a perk
        if period == "year":
            near = text[max(text.rfind("\n", 0, m.start()) + 1, m.start() - 60):m.start()]
            if NOT_PAY_BEFORE.search(re.split(r"[.!?;]\s", near)[-1]):  # same sentence, 60 characters
                continue  # "Health Insurance (Medical plan) - up to $30,000 per year": a benefit, not the salary
        return {"min": lo, "max": hi, "currency": currency, "period": period,
                "evidence": _quote(text, m.start(), m.end())}
    return lakh[1] if lakh else None


def capacity(text: str) -> tuple[dict | None, dict | None]:
    """(explicit positions {value, evidence}, hint {value: "multiple", evidence}); never a guess."""
    m, q = _first(POSITIONS, text)
    if m:
        n = _num(next(g for g in m.groups() if g))
        if n and 1 <= n <= 50:
            return {"value": n, "evidence": q}, None
    m, q = _first(MULTIPLE, text)
    return None, ({"value": "multiple", "evidence": q} if m else None)


# ---------------------------------------------------------------- the whole object

def extract(job: JobInput) -> dict:
    title = (job.title or "").strip()
    text = clean_text(job.description)
    full = title + "\n" + text
    out: dict = {"rules_version": RULES_VERSION, "description_chars": len(text)}

    # skills first: role family can fall back on them
    levels = skills_by_level(title, text)
    skill_ids = list(levels["mandatory"]) + list(levels["preferred"]) + list(levels["mentioned"])
    out["skills"] = {lvl: [{"id": sid, "label": ontology.BY_ID[sid].label, "evidence": q} for sid, q in items.items()]
                     for lvl, items in levels.items()}
    out["certifications"] = []
    heads = {}  # certification -> heading of the section it is written under
    for head, body in split_sections(text):
        for cid in ontology.find_certifications(body):
            heads.setdefault(cid, head)
    for cid, phrase in ontology.find_certifications(full).items():
        at = full.lower().find(phrase.lower())
        q = _quote(full, at, at + len(phrase))
        head = heads.get(cid, "")
        if PREFERRED_LINE.search(q) or PREFERRED_HEAD.search(head):
            level = "preferred"
        elif REQUIRED_LINE.search(q) or REQUIRED_HEAD.search(head):
            level = "mandatory"
        else:
            level = "mentioned"
        out["certifications"].append({"id": cid, "label": ontology.CERTIFICATIONS[cid][0], "level": level, "evidence": q})

    fam, ev = role_family(title, skill_ids, list(levels["mandatory"]))
    if fam and re.search(r"\bdevops\b|\bsre\b|site reliability", title, re.I) and fam != "devops_cloud":
        fam, ev = "devops_cloud", title
    elif (fam == "devops_cloud" and SOFTWARE_STACK.search(title)
          and not re.search(r"\bdevops\b|\bsre\b|site reliability|cloud (?:engineer|architect|ops)|platform engineer|"
                            r"infrastructure|kubernetes|terraform", title, re.I)):
        fam, ev = "software_engineering", title
    dept = re.split(r"[;,]", job.tags or "")[0]
    if (fam in ("software_engineering", "tech_other") and MANUFACTURING_DEPT.search(dept)
            and not re.search(r"\b(?:software|developer|sde|swe|it|data|cloud|devops|firmware|embedded)\b", title, re.I)):
        fam, ev = "other_engineering", f"{title} | department: {dept.strip()}"
    out["role_family"] = _f(fam, "rule", ev) if fam else _f(None, None)
    out["is_tech"] = None if fam is None else fam in TECH_FAMILIES
    plats = ontology.platforms_of(skill_ids)
    specs = []
    for sid in list(levels["mandatory"]) + list(levels["preferred"]):
        sk = ontology.BY_ID[sid]
        if sk.spec and f"{sk.platform}:{sk.spec}" not in specs:
            specs.append(f"{sk.platform}:{sk.spec}")
    out["platforms"] = plats
    out["specializations"] = specs

    # seniority: the source's field, then the title ("Engineer 2" too), then tags, then an explicit JD phrase
    out["seniority"] = _f(None, None)
    if job.seniority:
        lvl = seniority_from_title(job.seniority)
        out["seniority"] = _f(lvl or job.seniority.strip().lower(), "api", job.seniority)
    elif seniority_from_title(title):
        out["seniority"] = _f(seniority_from_title(title), "rule", title)
    elif SENIORITY_NUMBER.search(title):
        n = SENIORITY_NUMBER.search(title).group(1)
        out["seniority"] = _f({"1": "junior", "2": "mid", "3": "senior", "4": "senior"}[n], "rule", title)
    elif job.tags and seniority_from_title(job.tags) and seniority_from_title(job.tags) != "junior":
        out["seniority"] = _f(seniority_from_title(job.tags), "api", job.tags)  # "i" / "associate" in tags is too loose
    else:
        m, q = _first(SENIORITY_IN_JD, text)
        if m:
            word = next((g for g in m.groups() if g), "").lower()
            out["seniority"] = _f(word if word in ("junior", "mid", "senior") else "junior", "rule", q)
        elif job.employment_type and re.search(r"\bearly careers?\b|\bgraduate\b|\bentry[- ]level\b", job.employment_type, re.I):
            out["seniority"] = _f("junior", "api", job.employment_type)

    total, per_skill = experience(text, skill_ids)
    out["experience_years"] = _f({"min": total["min"], "max": total["max"]}, "rule", total["evidence"]) if total else _f(None, None)
    # A separate, derived pointer (never written into seniority): what the stated minimum years usually mean.
    yrs = (total or {}).get("min")
    out["seniority_from_years"] = (
        _f("junior" if yrs < 2 else "mid" if yrs < 5 else "senior", "derived", total["evidence"]) if yrs is not None else _f(None, None))
    out["skill_experience"] = {sid: {"min": v["min"], "max": v["max"], "evidence": v["evidence"]} for sid, v in per_skill.items()}

    # work model, in order: the source's field, the location text, the tags, the title + JD text, a remote-only board.
    # Hybrid before remote before onsite: "Remote or Hybrid" is recorded as hybrid (the stricter reading for Agent 03).
    wm = _f(job.workplace_type, "api", job.workplace_type) if job.workplace_type else None
    for field_text in (job.location_raw, job.tags):
        if wm is None and field_text:
            for name, pat in (("hybrid", LOC_HYBRID), ("remote", LOC_REMOTE), ("onsite", LOC_ONSITE)):
                if pat.search(field_text):
                    wm = _f(name, "api", field_text)
                    break
    if wm is None:
        for name, pat in (("onsite", ONSITE_STRONG), ("remote", REMOTE_STRONG), ("hybrid", HYBRID), ("remote", REMOTE),
                          ("onsite", ONSITE), ("onsite", ONSITE_PLACE)):
            m, q = _first_real(pat, full, skip=WM_PERKS if pat is ONSITE_STRONG
                               else re.compile(WM_PERKS.pattern + "|" + WM_NEGATED.pattern
                                               + ("|" + ONSITE_VISIT.pattern if pat is ONSITE_PLACE else ""), re.I))
            if m:
                wm = _f(name, "rule", q)
                break
    if wm is None and (job.source or "").lower() in REMOTE_ONLY_BOARDS:
        wm = _f("remote", "api", f"source {job.source} lists remote jobs only")
    out["work_model"] = wm or _f(None, None)

    countries = []
    if job.countries_allowed:
        countries.append({"value": job.countries_allowed, "source": "api", "evidence": job.countries_allowed})
    for pat, label in ((ANYWHERE, "anywhere"), (INDIA_OK, "india")):
        m, q = _first_real(pat, full, skip=COUNTRY_SKIP)
        if m:
            countries.append({"value": label, "source": "rule", "evidence": q})
    for m in COUNTRY_ONLY.finditer(full):
        name = (m.group(1) or m.group(2) or "").strip()
        if name:
            countries.append({"value": f"only:{name}", "source": "rule", "evidence": _quote(full, m.start(), m.end())})
    out["eligible_countries"] = countries

    # engagement, in order: the source's job type, its employment type / tags text, the title + JD text, a stated duration
    eng = _f(API_ENGAGEMENT[job.job_type], "api", job.employment_type or job.job_type) if job.job_type in API_ENGAGEMENT else None
    for field_text in (job.employment_type, job.tags):
        if eng is None and field_text:
            norm = field_text.replace("_", " ").replace("-", " ")
            for name, pat in EMPLOYMENT_FIELD:
                if pat.search(norm):
                    eng = _f(name, "api", field_text)
                    break
    if eng is None and TITLE_INTERN.search(title):
        eng = _f("internship", "rule", title)
    if eng is None and TITLE_PART_TIME.search(title) and not re.search(r"therap|physical|rehab|\bdpt\b", title, re.I):
        eng = _f("part_time", "rule", title)
    if eng is None and TITLE_CONTRACT.search(title):
        eng = _f("contract", "rule", title)
    if eng is None:
        for name, pat in ENGAGEMENT:
            weak = name in ("part_time", "internship") or (name == "contract" and pat is ENGAGEMENT[-2][1])
            skip = (re.compile(FULL_TIME_TOO.pattern + "|" + ENGAGEMENT_POLICY.pattern + "|" + PART_TIME_OPTION.pattern, re.I)
                    if name == "part_time"
                    else ENGAGEMENT_POLICY if weak
                    else FREELANCE_SKIP if name == "freelance" else ENGAGEMENT_NEGATED if name == "contract" else None)
            m, q = _first_real(pat, full, skip=skip)
            if m:
                if name == "part_time" and PART_TIME_CONTRACT.search(_sentence(full, m.start(), m.end())):
                    name = "contract"  # "part-time contractor": a contract with few hours (rules-24)
                eng = _f(name, "rule", q)
                break
    if eng is None:
        m, q = _first_real(DURATION, text)  # "Duration: 6 months" is a contract even when the word is missing
        if m:
            eng = _f("contract", "rule", q)
    out["engagement"] = eng or _f(None, None)

    found, open_terms = restrictions(full)
    out["restrictions"] = found
    out["contracting_open"] = open_terms

    if job.salary_min is not None or job.salary_max is not None:
        out["commercial"] = _f({"min": job.salary_min, "max": job.salary_max, "currency": job.currency, "period": job.salary_period},
                               "api", None)
    else:
        c = commercial_from_text(text, job.country)
        out["commercial"] = _f({k: c[k] for k in ("min", "max", "currency", "period")}, "rule", c["evidence"]) if c else _f(None, None)

    m, q = _first(DURATION, text)
    if m:
        g = m.groups()
        n, unit = next((g[i], g[i + 1]) for i in range(0, len(g), 2) if g[i])
        unit = unit.lower().rstrip("s")
        unit = "month" if unit in ("month", "mo") else unit
        out["duration"] = _f({"value": int(n), "unit": unit}, "rule", q)
    else:
        out["duration"] = _f(None, None)
    m, q = _first(START, text)
    out["start"] = _f(m.group(0), "rule", q) if m else _f(None, None)
    out["published_at"] = _f(job.posted_at.isoformat() if job.posted_at else None, "api" if job.posted_at else None)

    out["requisition_id"] = _f(None, None)
    for m in REQUISITION.finditer(full):
        if any(ch.isdigit() for ch in m.group(1)):  # "Job ID: R-12345", not "Job code: senior"
            out["requisition_id"] = _f(m.group(1), "rule", _quote(full, m.start(), m.end()))
            break

    # for dedup: the JD says it is open in several places, and a fingerprint of the JD text (near-identical JDs)
    m, q = _first(MULTI_LOCATION, full + "\n" + (job.location_raw or ""))
    loc_list = bool(job.location_raw and (";" in job.location_raw or re.search(r"\s(?:/|\||or)\s", job.location_raw)
                                         or len(re.findall(r",\s*[A-Z]{2}\b", job.location_raw)) >= 2))
    out["multi_location"] = (_f(True, "rule", q) if m else _f(True, "api", job.location_raw) if loc_list else _f(None, None))
    out["text_simhash"] = text_simhash(text)

    explicit, hint = capacity(full)
    out["positions_explicit"] = _f(explicit["value"], "rule", explicit["evidence"]) if explicit else _f(None, None)
    out["positions_hint"] = hint  # "multiple" when said, never turned into a number
    return out
