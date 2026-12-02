"""
Technology ontology v1 (Agent 2). Keyword matching alone is not enough: "ServiceNow ITSM" and "ServiceNow ITOM"
overlap but are not interchangeable. Every skill here belongs to a platform (and, where it matters, a
specialization), has synonyms, and may name equivalent or adjacent skills.

    find_skills(text)            -> {skill_id: first matching phrase}   (skills only from this list)
    find_certifications(text)    -> {cert_id: first matching phrase}
    compare_skills(required, candidate) -> per required skill: exact / equivalent / adjacent / unverified / missing_mandatory

Add skills by adding rows; no other code changes. Ids are stable: they are stored in job_intel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Skill:
    id: str
    label: str
    platform: str                      # servicenow, salesforce, sap, microsoft, workday, oracle, data, software, cloud, qa, ai, security
    synonyms: tuple[str, ...]          # phrases as written in JDs (case-insensitive, whole words)
    spec: str | None = None            # specialization inside the platform, e.g. "ITOM"
    equivalent: tuple[str, ...] = ()   # skill ids that do the same job (another product / older name)
    adjacent: tuple[str, ...] = ()     # skill ids that transfer partly
    needs_context: tuple[str, ...] = field(default=())  # only count when one of these skill ids is also found


S = Skill
SKILLS: list[Skill] = [
    # ---------------- ServiceNow
    S("servicenow", "ServiceNow", "servicenow", ("servicenow", "service now", "snow platform")),
    S("sn_itsm", "ServiceNow ITSM", "servicenow", ("itsm", "it service management"), spec="ITSM"),
    S("sn_itom", "ServiceNow ITOM", "servicenow", ("itom", "it operations management"), spec="ITOM"),
    S("sn_discovery", "ServiceNow Discovery", "servicenow", ("servicenow discovery", "itom discovery", "discovery"),
      spec="ITOM", adjacent=("sn_service_mapping",), needs_context=("servicenow", "sn_itom")),
    S("sn_service_mapping", "Service Mapping", "servicenow", ("service mapping",), spec="ITOM", adjacent=("sn_discovery",)),
    S("sn_event_mgmt", "Event Management", "servicenow", ("event management",), spec="ITOM", needs_context=("servicenow", "sn_itom")),
    S("sn_cmdb", "CMDB", "servicenow", ("cmdb", "configuration management database"), spec="CMDB/CSDM", adjacent=("sn_csdm",)),
    S("sn_csdm", "CSDM", "servicenow", ("csdm", "common service data model"), spec="CMDB/CSDM", adjacent=("sn_cmdb",)),
    S("sn_secops", "ServiceNow SecOps", "servicenow", ("secops", "security operations", "security incident response", "vulnerability response"),
      spec="SecOps", needs_context=("servicenow",)),
    S("sn_ham", "Hardware Asset Management", "servicenow", ("ham pro", "hardware asset management"), spec="HAM/SAM", adjacent=("sn_sam",)),
    S("sn_sam", "Software Asset Management", "servicenow", ("sam pro", "software asset management"), spec="HAM/SAM", adjacent=("sn_ham",)),
    S("sn_hrsd", "HR Service Delivery", "servicenow", ("hrsd", "hr service delivery"), spec="HRSD"),
    S("sn_csm", "Customer Service Management", "servicenow", ("customer service management", "servicenow csm"), spec="CSM"),
    S("sn_spm", "Strategic Portfolio Management", "servicenow", ("itbm", "strategic portfolio management", "servicenow spm"), spec="SPM"),
    S("sn_grc", "ServiceNow GRC / IRM", "servicenow", ("servicenow grc", "integrated risk management", "irm"), spec="GRC", needs_context=("servicenow",)),
    S("sn_flow", "Flow Designer", "servicenow", ("flow designer", "workflow editor")),
    S("sn_integration_hub", "IntegrationHub", "servicenow", ("integrationhub", "integration hub"), needs_context=("servicenow",)),
    S("sn_service_portal", "Service Portal", "servicenow", ("service portal",), needs_context=("servicenow",)),
    S("sn_glide", "Glide scripting", "servicenow", ("glide", "glidescript", "glide api", "business rules", "client scripts", "script includes"),
      needs_context=("servicenow",)),

    # ---------------- Salesforce
    S("salesforce", "Salesforce", "salesforce", ("salesforce", "sfdc", "force.com")),
    S("sf_apex", "Apex", "salesforce", ("apex",), needs_context=("salesforce",)),
    S("sf_lwc", "Lightning Web Components", "salesforce", ("lwc", "lightning web components", "lightning web component"), adjacent=("sf_aura",)),
    S("sf_aura", "Aura Components", "salesforce", ("aura components", "aura component", "aura framework"), adjacent=("sf_lwc",)),
    S("sf_visualforce", "Visualforce", "salesforce", ("visualforce",)),
    S("sf_soql", "SOQL", "salesforce", ("soql", "sosl")),
    S("sf_sales_cloud", "Sales Cloud", "salesforce", ("sales cloud",), spec="Sales Cloud", adjacent=("sf_service_cloud",)),
    S("sf_service_cloud", "Service Cloud", "salesforce", ("service cloud",), spec="Service Cloud", adjacent=("sf_sales_cloud",)),
    S("sf_experience_cloud", "Experience Cloud", "salesforce", ("experience cloud", "community cloud"), spec="Experience Cloud"),
    S("sf_marketing_cloud", "Marketing Cloud", "salesforce", ("marketing cloud", "pardot", "account engagement"), spec="Marketing Cloud"),
    S("sf_revenue_cloud", "Revenue Cloud", "salesforce", ("revenue cloud", "revenue lifecycle management"), spec="Revenue Cloud", equivalent=("sf_cpq",)),
    S("sf_cpq", "Salesforce CPQ", "salesforce", ("salesforce cpq", "steelbrick", "cpq"), spec="Revenue Cloud", equivalent=("sf_revenue_cloud",),
      needs_context=("salesforce",)),
    S("sf_field_service", "Field Service", "salesforce", ("field service lightning", "salesforce field service", "fsl"), spec="Field Service",
      needs_context=("salesforce",)),
    S("sf_omnistudio", "OmniStudio / Vlocity", "salesforce", ("omnistudio", "vlocity", "industries cloud"), spec="Industries"),
    S("sf_data_cloud", "Data Cloud", "salesforce", ("salesforce data cloud", "data cloud", "salesforce cdp"), needs_context=("salesforce",)),
    S("mulesoft", "MuleSoft", "salesforce", ("mulesoft", "anypoint"), adjacent=("sap_cpi",)),

    # ---------------- SAP
    S("sap", "SAP", "sap", ("sap",)),
    S("sap_s4hana", "SAP S/4HANA", "sap", ("s/4hana", "s4hana", "s/4 hana", "s4 hana"), equivalent=("sap_ecc",)),
    S("sap_ecc", "SAP ECC", "sap", ("sap ecc", "ecc 6.0", "r/3"), equivalent=("sap_s4hana",)),
    S("sap_abap", "ABAP", "sap", ("abap", "abap on hana", "rap model")),
    S("sap_btp", "SAP BTP", "sap", ("sap btp", "business technology platform", "btp")),
    S("sap_fico", "SAP FICO", "sap", ("sap fico", "fico", "fi/co", "sap fi", "sap co"), spec="Finance", needs_context=("sap",)),
    S("sap_mm", "SAP MM", "sap", ("sap mm",), spec="Logistics", adjacent=("sap_sd",)),
    S("sap_sd", "SAP SD", "sap", ("sap sd",), spec="Logistics", adjacent=("sap_mm",)),
    S("sap_pp", "SAP PP", "sap", ("sap pp",), spec="Logistics"),
    S("sap_ewm", "SAP EWM", "sap", ("sap ewm", "extended warehouse management"), spec="Logistics"),
    S("sap_successfactors", "SAP SuccessFactors", "sap", ("successfactors",), spec="HCM", equivalent=("sap_hcm",)),
    S("sap_hcm", "SAP HCM", "sap", ("sap hcm", "sap hr"), spec="HCM", equivalent=("sap_successfactors",)),
    S("sap_basis", "SAP Basis", "sap", ("sap basis", "basis administration"), spec="Basis/Security"),
    S("sap_bw", "SAP BW", "sap", ("sap bw", "bw/4hana", "bw4hana")),
    S("sap_fiori", "SAP Fiori / UI5", "sap", ("fiori", "sapui5", "ui5")),
    S("sap_ariba", "SAP Ariba", "sap", ("ariba",)),
    S("sap_cpi", "SAP Integration (CPI / PI/PO)", "sap", ("sap cpi", "cloud platform integration", "sap pi/po", "pi/po", "sap pi", "sap po", "integration suite"),
      adjacent=("mulesoft",)),
    S("sap_data_migration", "SAP data migration", "sap", ("lsmw", "migration cockpit", "sap data services", "bods", "syniti")),

    # ---------------- Microsoft
    S("d365", "Dynamics 365", "microsoft", ("dynamics 365", "d365", "dynamics crm", "microsoft dynamics")),
    S("d365_fo", "D365 Finance & Operations", "microsoft", ("finance and operations", "d365 f&o", "d365 fo", "dynamics ax", "d365 finance", "d365 scm"),
      spec="F&O", equivalent=("d365_bc",)),
    S("d365_bc", "Business Central", "microsoft", ("business central", "dynamics nav", "navision"), spec="BC", equivalent=("d365_fo",)),
    S("d365_ce", "D365 Customer Engagement", "microsoft", ("customer engagement", "d365 ce", "d365 sales", "d365 customer service"), spec="CE",
      needs_context=("d365",)),
    S("power_platform", "Power Platform", "microsoft", ("power platform",)),
    S("power_apps", "Power Apps", "microsoft", ("power apps", "powerapps", "canvas apps", "model-driven apps"), spec="Power Platform"),
    S("power_automate", "Power Automate", "microsoft", ("power automate", "microsoft flow"), spec="Power Platform"),
    S("power_bi", "Power BI", "microsoft", ("power bi", "powerbi", "dax"), adjacent=("tableau",)),
    S("dataverse", "Dataverse", "microsoft", ("dataverse", "common data service"), spec="Power Platform"),
    S("sharepoint", "SharePoint", "microsoft", ("sharepoint", "spfx")),
    S("x_plus_plus", "X++", "microsoft", ("x++",)),
    S("dotnet", ".NET", "microsoft", (".net", "asp.net", ".net core", "dotnet")),
    S("csharp", "C#", "microsoft", ("c#", "csharp")),
    S("m365", "Microsoft 365", "microsoft", ("microsoft 365", "office 365", "o365", "intune", "exchange online")),

    # ---------------- Data engineering
    S("sql", "SQL", "data", ("sql", "t-sql", "pl/sql", "postgresql", "postgres", "mysql", "sql server", "oracle database")),
    S("spark", "Apache Spark", "data", ("spark", "pyspark", "spark sql"), adjacent=("hadoop",)),
    S("databricks", "Databricks", "data", ("databricks", "delta lake"), adjacent=("spark",)),
    S("snowflake", "Snowflake", "data", ("snowflake",), adjacent=("redshift", "bigquery", "synapse")),
    S("redshift", "Amazon Redshift", "data", ("redshift",), adjacent=("snowflake", "bigquery", "synapse")),
    S("bigquery", "BigQuery", "data", ("bigquery", "big query"), adjacent=("snowflake", "redshift", "synapse")),
    S("synapse", "Azure Synapse", "data", ("synapse",), adjacent=("snowflake", "redshift", "bigquery")),
    S("airflow", "Airflow", "data", ("airflow", "mwaa", "cloud composer"), adjacent=("adf",),
      needs_context=("python", "sql", "etl", "spark", "kafka", "dbt", "snowflake", "databricks")),
    S("adf", "Azure Data Factory", "data", ("azure data factory", "adf"), adjacent=("airflow", "aws_glue")),
    S("aws_glue", "AWS Glue", "data", ("aws glue", "glue"), adjacent=("adf",), needs_context=("aws",)),
    S("kafka", "Kafka", "data", ("kafka", "confluent", "kinesis")),
    S("dbt", "dbt", "data", ("dbt",)),
    S("etl", "ETL / ELT", "data", ("etl", "elt", "data pipelines", "data pipeline")),
    S("informatica", "Informatica", "data", ("informatica", "iics", "powercenter"), adjacent=("talend",)),
    S("talend", "Talend", "data", ("talend",), adjacent=("informatica",)),
    S("hadoop", "Hadoop", "data", ("hadoop", "hive", "hdfs"), adjacent=("spark",)),
    S("data_modeling", "Data modeling", "data", ("data modeling", "data modelling", "dimensional modeling", "star schema")),
    S("tableau", "Tableau", "data", ("tableau",), adjacent=("power_bi",)),

    # ---------------- Software / full-stack
    S("python", "Python", "software", ("python",)),
    S("java", "Java", "software", ("java", "j2ee", "jakarta ee"), adjacent=("kotlin",)),
    S("kotlin", "Kotlin", "software", ("kotlin",), adjacent=("java",)),
    S("spring", "Spring Boot", "software", ("spring boot", "spring framework", "springboot")),
    S("javascript", "JavaScript", "software", ("javascript", "ecmascript", "es6")),
    S("typescript", "TypeScript", "software", ("typescript",)),
    S("react", "React", "software", ("=React", "reactjs", "react.js", "react native"), adjacent=("angular", "vue")),
    S("angular", "Angular", "software", ("angular", "angularjs"), adjacent=("react", "vue")),
    S("vue", "Vue", "software", ("vue", "vue.js", "vuejs", "nuxt"), adjacent=("react", "angular")),
    S("nextjs", "Next.js", "software", ("next.js", "nextjs"), adjacent=("react",)),
    S("nodejs", "Node.js", "software", ("node.js", "nodejs", "node js", "express.js", "nestjs")),
    S("django", "Django", "software", ("django",), adjacent=("fastapi", "flask")),
    S("fastapi", "FastAPI", "software", ("fastapi",), adjacent=("django", "flask")),
    S("flask", "Flask", "software", ("flask",), adjacent=("django", "fastapi")),
    S("golang", "Go", "software", ("golang", "go lang")),
    S("ruby", "Ruby on Rails", "software", ("ruby on rails", "rails", "ruby")),
    S("php", "PHP", "software", ("php", "laravel", "symfony")),
    S("graphql", "GraphQL", "software", ("graphql",)),
    S("rest_api", "REST APIs", "software", ("rest api", "rest apis", "restful", "rest services")),
    S("microservices", "Microservices", "software", ("microservices", "micro-services", "microservice")),
    S("ios", "iOS / Swift", "software", ("swift", "swiftui", "ios development"), adjacent=("android",)),
    S("android", "Android", "software", ("android",), adjacent=("ios",)),

    # ---------------- Cloud / DevOps
    S("aws", "AWS", "cloud", ("aws", "amazon web services", "ec2", "aws lambda", "s3"), adjacent=("azure", "gcp")),
    S("azure", "Azure", "cloud", ("azure", "microsoft azure"), adjacent=("aws", "gcp")),
    S("gcp", "Google Cloud", "cloud", ("gcp", "google cloud"), adjacent=("aws", "azure")),
    S("docker", "Docker", "cloud", ("docker", "containerization", "containerized", "containerised")),
    S("kubernetes", "Kubernetes", "cloud", ("kubernetes", "k8s", "eks", "aks", "gke", "openshift")),
    S("terraform", "Terraform", "cloud", ("terraform",), adjacent=("cloudformation", "iac")),
    S("cloudformation", "CloudFormation", "cloud", ("cloudformation", "aws cdk", "bicep"), adjacent=("terraform",)),
    S("ansible", "Ansible", "cloud", ("ansible", "puppet")),
    S("ci_cd", "CI/CD", "cloud", ("ci/cd", "jenkins", "github actions", "gitlab ci", "azure devops", "circleci")),
    S("linux", "Linux", "cloud", ("linux", "unix", "bash", "shell scripting", "linux kernel", "kernel development")),

    # ---------------- QA
    S("selenium", "Selenium", "qa", ("selenium", "webdriver"), adjacent=("playwright", "cypress")),
    S("playwright", "Playwright", "qa", ("playwright",), adjacent=("selenium", "cypress")),
    S("cypress", "Cypress", "qa", ("cypress",), adjacent=("selenium", "playwright"),
      needs_context=("javascript", "typescript", "test_automation", "selenium", "playwright", "react")),
    S("appium", "Appium", "qa", ("appium",)),
    S("test_automation", "Test automation", "qa", ("test automation", "automation testing", "automated testing", "sdet")),
    S("manual_testing", "Manual testing", "qa", ("manual testing", "regression testing", "uat")),
    S("performance_testing", "Performance testing", "qa", ("jmeter", "loadrunner", "performance testing", "load testing")),
    S("api_testing", "API testing", "qa", ("postman", "rest assured", "api testing")),

    # ---------------- AI / ML / GenAI
    S("machine_learning", "Machine learning", "ai", ("machine learning", "ml models", "scikit-learn", "sklearn")),
    S("deep_learning", "Deep learning", "ai", ("deep learning", "pytorch", "tensorflow", "keras")),
    S("llm", "LLMs / GenAI", "ai", ("llm", "llms", "large language model", "large language models", "generative ai", "genai", "gpt")),
    S("rag", "RAG", "ai", ("rag", "retrieval-augmented", "retrieval augmented", "vector database", "pgvector", "pinecone",
                           "embeddings", "vector search", "semantic search")),  # last 3: v5 (1 Dec)
    S("langchain", "LangChain", "ai", ("langchain", "llamaindex", "langgraph")),
    S("nlp", "NLP", "ai", ("nlp", "natural language processing")),
    S("mlops", "MLOps / LLMOps", "ai", ("mlops", "llmops", "mlflow", "sagemaker", "vertex ai")),
    S("computer_vision", "Computer vision", "ai", ("computer vision", "opencv")),

    # ---------------- Security
    S("cybersecurity", "Cybersecurity", "security", ("cybersecurity", "cyber security", "information security", "infosec")),
    S("siem", "SIEM", "security", ("siem", "splunk", "microsoft sentinel", "qradar")),
    S("iam", "Identity & access", "security", ("okta", "sailpoint", "cyberark", "identity and access management", "active directory")),
]

# ---------------- v2 additions (25 Nov): deeper SAP, Microsoft, data, cloud / DevOps, full-stack
SKILLS += [
    # SAP
    S("sap_wm", "SAP WM", "sap", ("sap wm",), spec="Logistics", equivalent=("sap_ewm",)),
    S("sap_qm", "SAP QM", "sap", ("sap qm",), spec="Logistics"),
    S("sap_pm", "SAP PM / Plant Maintenance", "sap", ("sap pm", "plant maintenance"), spec="Logistics", needs_context=("sap", "sap_s4hana", "sap_ecc")),
    S("sap_ps", "SAP PS", "sap", ("sap ps", "project system"), spec="Finance", needs_context=("sap", "sap_s4hana", "sap_ecc")),
    S("sap_tm", "SAP TM", "sap", ("sap tm", "transportation management"), spec="Logistics", needs_context=("sap", "sap_s4hana")),
    S("sap_ibp", "SAP IBP / APO", "sap", ("sap ibp", "integrated business planning", "sap apo"), spec="Planning"),
    S("sap_mdg", "SAP MDG", "sap", ("sap mdg", "master data governance"), spec="Data"),
    S("sap_hana", "SAP HANA", "sap", ("sap hana", "hana"), needs_context=("sap", "sap_s4hana", "sap_bw")),
    S("sap_sac", "SAP Analytics Cloud", "sap", ("sap analytics cloud", "sac"), spec="Analytics", needs_context=("sap", "sap_s4hana", "sap_bw")),
    S("sap_bpc", "SAP BPC", "sap", ("sap bpc", "business planning and consolidation"), spec="Analytics"),
    S("sap_cap", "SAP CAP", "sap", ("cloud application programming", "cap model", "sap cap"), adjacent=("sap_btp",)),
    S("sap_security", "SAP Security / GRC", "sap", ("sap security", "sap grc", "grc access control"), spec="Basis/Security"),
    S("sap_commerce", "SAP Commerce / CX", "sap", ("sap commerce", "hybris", "sap c4c", "sap cx", "sap sales cloud"), spec="CX"),
    S("sap_concur", "SAP Concur", "sap", ("sap concur", "concur expense", "concur travel")),
    S("sap_fieldglass", "SAP Fieldglass", "sap", ("fieldglass",)),

    # Microsoft
    S("d365_field_service", "D365 Field Service", "microsoft", ("d365 field service", "dynamics 365 field service"), spec="CE"),
    S("d365_customer_insights", "D365 Customer Insights / Marketing", "microsoft", ("customer insights", "d365 marketing", "dynamics 365 marketing"),
      spec="CE", needs_context=("d365",)),
    S("d365_project_ops", "D365 Project Operations", "microsoft", ("project operations", "project service automation"), spec="CE", needs_context=("d365",)),
    S("power_pages", "Power Pages", "microsoft", ("power pages", "power apps portals"), spec="Power Platform"),
    S("copilot_studio", "Copilot Studio", "microsoft", ("copilot studio", "power virtual agents"), spec="Power Platform"),
    S("logic_apps", "Logic Apps", "microsoft", ("logic apps",), adjacent=("power_automate",)),
    S("azure_functions", "Azure Functions", "microsoft", ("azure functions",)),
    S("azure_apim", "Azure API Management", "microsoft", ("azure api management", "apim")),
    S("entra_id", "Entra ID / Azure AD", "microsoft", ("entra id", "azure ad", "azure active directory"), adjacent=("iam",)),
    S("ms_fabric", "Microsoft Fabric", "microsoft", ("microsoft fabric", "ms fabric"), adjacent=("synapse", "databricks")),
    S("ssis", "SSIS", "microsoft", ("ssis",), adjacent=("adf", "informatica")),
    S("ssrs", "SSRS / SSAS", "microsoft", ("ssrs", "ssas"), adjacent=("power_bi",)),
    S("blazor", "Blazor", "microsoft", ("blazor",)),

    # Data
    S("flink", "Apache Flink", "data", ("flink",), adjacent=("spark", "kafka")),
    S("nifi", "Apache NiFi", "data", ("nifi",)),
    S("trino", "Trino / Presto", "data", ("trino", "presto")),
    S("lakehouse_formats", "Iceberg / Hudi / Delta", "data", ("apache iceberg", "iceberg tables", "apache hudi", "delta tables")),
    S("emr", "AWS EMR / Dataproc", "data", ("aws emr", "amazon emr", "dataproc"), adjacent=("spark",)),
    S("fivetran", "Fivetran / Matillion", "data", ("fivetran", "matillion", "stitch data"), adjacent=("adf",)),
    S("datastage", "IBM DataStage", "data", ("datastage",), adjacent=("informatica",)),
    S("looker", "Looker", "data", ("looker",), adjacent=("tableau", "power_bi")),
    S("qlik", "Qlik", "data", ("qlik", "qlikview", "qlik sense"), adjacent=("tableau", "power_bi")),
    S("data_quality", "Data quality", "data", ("data quality", "great expectations", "data observability")),
    S("mongodb", "MongoDB", "data", ("mongodb", "mongo"), adjacent=("cosmos_db", "dynamodb")),
    S("cassandra", "Cassandra", "data", ("cassandra", "scylladb")),
    S("dynamodb", "DynamoDB", "data", ("dynamodb",), adjacent=("mongodb", "cosmos_db")),
    S("cosmos_db", "Cosmos DB", "data", ("cosmos db", "cosmosdb"), adjacent=("mongodb", "dynamodb")),
    S("elasticsearch", "Elasticsearch / OpenSearch", "data", ("elasticsearch", "opensearch", "elk stack")),
    S("redis", "Redis", "data", ("redis",)),

    # Cloud / DevOps
    S("helm", "Helm", "cloud", ("helm charts", "helm"), needs_context=("kubernetes",)),
    S("argocd", "Argo CD / GitOps", "cloud", ("argo cd", "argocd", "gitops", "flux cd")),
    S("service_mesh", "Service mesh", "cloud", ("istio", "service mesh", "linkerd")),
    S("observability", "Monitoring / observability", "cloud", ("prometheus", "grafana", "datadog", "new relic", "cloudwatch",
                                                             "opentelemetry", "dynatrace", "alerting")),
    S("aws_containers", "ECS / Fargate", "cloud", ("amazon ecs", "aws ecs", "fargate"), adjacent=("kubernetes",)),
    S("serverless", "Serverless", "cloud", ("serverless", "aws lambda", "cloud functions"), adjacent=("azure_functions",)),
    S("vault", "HashiCorp Vault", "cloud", ("hashicorp vault",)),
    S("networking", "Cloud networking", "cloud", ("vpc", "tcp/ip", "load balancer", "load balancers", "dns", "vpn")),
    S("windows_server", "Windows Server", "cloud", ("windows server",)),

    # Full-stack / software
    S("html_css", "HTML / CSS", "software", ("html5", "css3", "html/css", "sass", "scss", "tailwind")),
    S("redux", "Redux", "software", ("redux", "zustand", "mobx"), adjacent=("react",)),
    S("svelte", "Svelte", "software", ("svelte", "sveltekit"), adjacent=("react", "vue")),
    S("react_native", "React Native", "software", ("react native",), adjacent=("react", "flutter")),
    S("flutter", "Flutter", "software", ("flutter", "dart"), adjacent=("react_native",)),
    S("hibernate", "Hibernate / JPA", "software", ("hibernate", "jpa"), needs_context=("java", "spring")),
    S("scala", "Scala", "software", ("scala",), adjacent=("java",)),
    S("rust", "Rust", "software", ("=Rust", "rustlang"), adjacent=("cpp",)),
    S("cpp", "C++", "software", ("c++", "cpp")),
    S("grpc", "gRPC", "software", ("grpc", "protobuf")),
    S("auth_protocols", "OAuth / SAML / SSO", "software", ("oauth", "oauth2", "saml", "openid connect", "oidc", "single sign-on", "sso")),
    S("unit_testing", "Unit testing", "software", ("junit", "pytest", "jest", "mocha", "xunit", "nunit", "unit testing", "tdd")),
]


# ---------------- v4 additions (30 Nov, unknown-skills report): general engineering skills seen at many companies.
# "IaC" is its own skill now (it was a Terraform synonym, but IaC can be CloudFormation, Bicep, Pulumi or Ansible).
SKILLS += [
    S("iac", "Infrastructure as Code", "cloud", ("infrastructure as code", "infrastructure-as-code", "iac", "pulumi"),
      adjacent=("terraform", "cloudformation", "ansible")),
    S("git", "Git / version control", "software", ("git", "github", "gitlab", "bitbucket", "version control", "source control")),
    S("nosql", "NoSQL databases", "data", ("nosql", "no-sql"), adjacent=("mongodb", "dynamodb", "cosmos_db", "cassandra")),
    S("powershell", "PowerShell", "microsoft", ("powershell", "power shell"), adjacent=("linux",)),
    S("rbac", "RBAC / access control", "security", ("rbac", "role-based access control", "role based access control"),
      adjacent=("iam",)),
    S("sre", "SRE / SLOs", "cloud", ("sre", "site reliability engineering", "slo", "slos", "sli", "slis", "error budget",
                                     "error budgets"), adjacent=("observability",)),
    S("cloud_native", "Cloud-native", "cloud", ("cloud-native", "cloud native"), adjacent=("kubernetes", "docker", "microservices")),
]


# ---------------- v5 additions (1 Dec, rules-24, unknown-skills report on live data: terms at 8+ companies). Generic
# words from the same report (architectures, patterns, reusable, deploying, rollback, on-premises, authentication ...)
# are left out on purpose: they name no skill a recruiter would search for.
SKILLS += [
    S("vmware", "VMware", "cloud", ("vmware", "vsphere", "esxi", "vcenter", "vsan", "nsx-t"), adjacent=("linux",)),
    S("security_frameworks", "Security frameworks (NIST / ISO 27001 / SOC 2)", "security",
      ("nist", "nist 800-53", "nist csf", "iso 27001", "iso/iec 27001", "soc 2", "soc2", "fedramp", "cmmc"),
      adjacent=("siem", "iam")),
    S("ai_agents", "AI agents / multi-agent", "ai", ("multi-agent", "multi agent", "ai agents", "agentic ai", "agentic"),
      adjacent=("llm", "langchain")),
    S("ms_defender", "Microsoft Defender", "security", ("microsoft defender", "defender for endpoint",
                                                        "defender for cloud", "defender xdr", "defender for office 365"),
      adjacent=("siem",)),
    S("encryption", "Encryption / key management", "security", ("encryption", "pki", "key management", "azure key vault",
                                                                 "aws kms", "secrets management"), adjacent=("vault",)),
]


# ---------------- v3 additions (26 Nov): Workday, Oracle, a few ServiceNow gaps (first draft: team review via ontology-export)
SKILLS += [
    # ServiceNow
    S("sn_atf", "Automated Test Framework", "servicenow", ("automated test framework", "servicenow atf"), needs_context=("servicenow",)),
    S("sn_fsm", "ServiceNow Field Service Management", "servicenow", ("servicenow fsm", "field service management"), spec="FSM",
      needs_context=("servicenow",)),
    S("sn_app_engine", "App Engine / App Engine Studio", "servicenow", ("app engine studio", "servicenow app engine"), needs_context=("servicenow",)),
    S("sn_now_assist", "Now Assist (GenAI)", "servicenow", ("now assist",)),
    S("sn_ui_builder", "UI Builder / Workspaces", "servicenow", ("ui builder", "next experience", "configurable workspace"),
      needs_context=("servicenow",)),

    # Workday
    S("workday", "Workday", "workday", ("workday",), adjacent=("oracle_fusion_hcm", "sap_successfactors")),
    S("wd_hcm", "Workday HCM", "workday", ("workday hcm", "workday core hcm", "core hcm"), spec="HCM", needs_context=("workday",),
      equivalent=("oracle_fusion_hcm", "sap_successfactors")),
    S("wd_recruiting", "Workday Recruiting", "workday", ("workday recruiting",), spec="HCM"),
    S("wd_compensation", "Workday Compensation", "workday", ("workday compensation", "advanced compensation"), spec="HCM", needs_context=("workday",)),
    S("wd_benefits", "Workday Benefits", "workday", ("workday benefits",), spec="HCM"),
    S("wd_absence_time", "Workday Absence / Time Tracking", "workday", ("workday absence", "workday time tracking", "absence management",
                                                                       "time tracking"), spec="HCM", needs_context=("workday",)),
    S("wd_talent", "Workday Talent / Learning", "workday", ("workday talent", "workday learning", "talent and performance"), spec="HCM",
      needs_context=("workday",)),
    S("wd_payroll", "Workday Payroll", "workday", ("workday payroll",), spec="Payroll"),
    S("wd_financials", "Workday Financials", "workday", ("workday financials", "workday financial management", "workday finance"),
      spec="Financials", equivalent=("oracle_fusion_fin",)),
    S("wd_integrations", "Workday Integrations (Studio / EIB / Core Connectors)", "workday",
      ("workday studio", "workday integrations", "eib", "enterprise interface builder", "core connectors", "pecci", "picof", "workday web services"),
      spec="Integrations", needs_context=("workday",), adjacent=("mulesoft", "oracle_oic")),
    S("wd_reporting", "Workday Reporting (Report Writer / Calculated Fields)", "workday",
      ("workday reporting", "report writer", "calculated fields", "composite reports", "workday prism", "prism analytics"),
      spec="Reporting", needs_context=("workday",)),
    S("wd_security", "Workday Security", "workday", ("workday security", "security groups", "business process configuration"),
      needs_context=("workday",)),
    S("wd_extend", "Workday Extend", "workday", ("workday extend",)),
    S("wd_adaptive", "Workday Adaptive Planning", "workday", ("adaptive planning", "adaptive insights", "workday adaptive"), spec="Planning",
      adjacent=("oracle_epm",)),

    # Oracle (applications; plain "Oracle Database" stays in sql)
    S("oracle_ebs", "Oracle E-Business Suite", "oracle", ("oracle ebs", "e-business suite", "oracle apps r12", "oracle r12", "ebs r12"),
      spec="EBS", equivalent=("oracle_fusion_fin",)),
    S("oracle_fusion", "Oracle Fusion Cloud", "oracle", ("oracle fusion", "fusion cloud", "oracle cloud erp", "oracle saas", "oracle cloud applications")),
    S("oracle_fusion_fin", "Oracle Fusion Financials", "oracle", ("fusion financials", "oracle financials", "oracle cloud financials",
                                                                   "oracle gl", "oracle ap", "oracle ar"), spec="ERP Finance",
      equivalent=("oracle_ebs", "wd_financials"), adjacent=("sap_fico",)),
    S("oracle_fusion_hcm", "Oracle Fusion HCM", "oracle", ("oracle hcm", "fusion hcm", "oracle hcm cloud"), spec="HCM",
      equivalent=("wd_hcm", "sap_successfactors")),
    S("oracle_fusion_scm", "Oracle Fusion SCM", "oracle", ("oracle scm", "fusion scm", "oracle scm cloud", "oracle procurement",
                                                           "oracle order management", "oracle inventory"), spec="SCM", adjacent=("sap_mm",)),
    S("oracle_ppm", "Oracle Project Portfolio Management", "oracle", ("oracle ppm", "oracle projects"), spec="ERP Finance"),
    S("oracle_epm", "Oracle EPM / Hyperion", "oracle", ("oracle epm", "hyperion", "pbcs", "epbcs", "fccs", "oracle essbase", "essbase",
                                                       "oracle planning and budgeting"), spec="EPM", adjacent=("sap_bpc", "wd_adaptive")),
    S("oracle_oic", "Oracle Integration Cloud (OIC)", "oracle", ("oracle integration cloud", "oic gen", "oracle oic", "oracle soa", "soa suite"),
      spec="Integration", adjacent=("mulesoft", "sap_cpi")),
    S("oracle_reports", "Oracle BI Publisher / OTBI", "oracle", ("bi publisher", "otbi", "oracle analytics", "oracle bi", "obiee", "fdi"),
      adjacent=("power_bi",)),
    S("oracle_apex", "Oracle APEX", "oracle", ("oracle apex",)),
    S("oracle_forms", "Oracle Forms / Reports", "oracle", ("oracle forms", "oracle reports", "oaf", "oracle workflow")),
    S("oracle_dba", "Oracle DBA / RAC / Exadata", "oracle", ("oracle dba", "oracle rac", "exadata", "oracle data guard", "oracle golden gate",
                                                         "goldengate", "rman"), spec="Database", adjacent=("sql",)),
    S("oci", "Oracle Cloud Infrastructure", "cloud", ("oracle cloud infrastructure", "oci cloud"), adjacent=("aws", "azure", "gcp")),
    S("netsuite", "NetSuite", "oracle", ("netsuite", "suitescript", "suiteflow", "suitetalk", "suiteanalytics"), spec="NetSuite"),
    S("peoplesoft", "PeopleSoft", "oracle", ("peoplesoft", "peoplecode", "people tools", "peopletools"), spec="PeopleSoft",
      equivalent=("oracle_fusion_hcm",)),
    S("oracle_jde", "JD Edwards", "oracle", ("jd edwards", "jde enterpriseone", "jde e1"), spec="JDE"),
]


# Certifications: id -> (label, platform, phrases)
CERTIFICATIONS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "sn_csa": ("ServiceNow Certified System Administrator (CSA)", "servicenow", ("certified system administrator", "servicenow csa", "csa certification", "csa certified")),
    "sn_cad": ("ServiceNow Certified Application Developer (CAD)", "servicenow", ("certified application developer", "servicenow cad", "cad certification", "cad certified")),
    "sn_cis_itsm": ("ServiceNow CIS-ITSM", "servicenow", ("cis-itsm", "cis itsm")),
    "sn_cis_discovery": ("ServiceNow CIS-Discovery", "servicenow", ("cis-discovery", "cis discovery")),
    "sn_cis_sm": ("ServiceNow CIS-Service Mapping", "servicenow", ("cis-sm", "cis-service mapping", "cis service mapping")),
    "sn_cis_ham": ("ServiceNow CIS-HAM", "servicenow", ("cis-ham",)),
    "sn_cis_sam": ("ServiceNow CIS-SAM", "servicenow", ("cis-sam",)),
    "sn_cis_hr": ("ServiceNow CIS-HR", "servicenow", ("cis-hr", "cis-hrsd")),
    "sn_cis_csm": ("ServiceNow CIS-CSM", "servicenow", ("cis-csm",)),
    "sf_admin": ("Salesforce Administrator", "salesforce", ("salesforce administrator certification", "salesforce certified administrator", "admin 201", "adm 201")),
    "sf_pd1": ("Salesforce Platform Developer I", "salesforce", ("platform developer i", "platform developer 1", "pd1")),
    "sf_pd2": ("Salesforce Platform Developer II", "salesforce", ("platform developer ii", "platform developer 2", "pd2")),
    "sf_app_architect": ("Salesforce Application Architect", "salesforce", ("application architect",)),
    "sf_cta": ("Salesforce Certified Technical Architect", "salesforce", ("certified technical architect", "salesforce cta")),
    "sf_cpq_specialist": ("Salesforce CPQ Specialist", "salesforce", ("cpq specialist",)),
    "az_900": ("Azure Fundamentals (AZ-900)", "microsoft", ("az-900",)),
    "az_104": ("Azure Administrator (AZ-104)", "microsoft", ("az-104",)),
    "az_204": ("Azure Developer (AZ-204)", "microsoft", ("az-204",)),
    "az_305": ("Azure Solutions Architect (AZ-305)", "microsoft", ("az-305", "az-303", "az-304")),
    "az_400": ("Azure DevOps Engineer (AZ-400)", "microsoft", ("az-400",)),
    "dp_203": ("Azure Data Engineer (DP-203)", "microsoft", ("dp-203",)),
    "pl_300": ("Power BI Data Analyst (PL-300)", "microsoft", ("pl-300", "da-100")),
    "pl_400": ("Power Platform Developer (PL-400)", "microsoft", ("pl-400",)),
    "pl_600": ("Power Platform Solution Architect (PL-600)", "microsoft", ("pl-600",)),
    "aws_saa": ("AWS Solutions Architect", "cloud", ("aws certified solutions architect", "aws solutions architect", "saa-c03")),
    "aws_dev": ("AWS Developer Associate", "cloud", ("aws certified developer", "aws developer associate")),
    "cka": ("Certified Kubernetes Administrator", "cloud", ("cka", "certified kubernetes administrator")),
    "pmp": ("PMP", "delivery", ("pmp",)),
    "csm_scrum": ("Certified ScrumMaster", "delivery", ("certified scrummaster", "certified scrum master", "psm i", "psm 1")),
    "cissp": ("CISSP", "security", ("cissp",)),
    "sap_certified": ("SAP certification", "sap", ("sap certified", "sap certification")),
    # v2 additions (25 Nov)
    "sn_cis_vr": ("ServiceNow CIS-Vulnerability Response", "servicenow", ("cis-vr", "cis-vulnerability response")),
    "sn_cis_sir": ("ServiceNow CIS-Security Incident Response", "servicenow", ("cis-sir", "cis-security incident response")),
    "sn_cis_rc": ("ServiceNow CIS-Risk and Compliance", "servicenow", ("cis-rc", "cis-risk and compliance", "cis-irm")),
    "sn_cis_spm": ("ServiceNow CIS-SPM", "servicenow", ("cis-spm", "cis-ppm")),
    "sf_adv_admin": ("Salesforce Advanced Administrator", "salesforce", ("advanced administrator",)),
    "sf_app_builder": ("Salesforce Platform App Builder", "salesforce", ("platform app builder",)),
    "sf_js_dev": ("Salesforce JavaScript Developer I", "salesforce", ("javascript developer i", "javascript developer 1")),
    "sf_data_architect": ("Salesforce Data Architect", "salesforce", ("salesforce data architect", "data architecture and management designer")),
    "sf_integration_architect": ("Salesforce Integration Architect", "salesforce", ("integration architect", "integration architecture designer")),
    "sf_mc_email": ("Marketing Cloud Email Specialist", "salesforce", ("marketing cloud email specialist",)),
    "sf_mc_consultant": ("Marketing Cloud Consultant", "salesforce", ("marketing cloud consultant",)),
    "sf_sales_consultant": ("Sales Cloud Consultant", "salesforce", ("sales cloud consultant",)),
    "sf_service_consultant": ("Service Cloud Consultant", "salesforce", ("service cloud consultant",)),
    "sf_exp_consultant": ("Experience Cloud Consultant", "salesforce", ("experience cloud consultant", "community cloud consultant")),
    "sf_fs_consultant": ("Field Service Consultant", "salesforce", ("field service consultant", "field service lightning consultant")),
    "sf_omnistudio_dev": ("OmniStudio Developer", "salesforce", ("omnistudio developer", "omnistudio consultant")),
    "mulesoft_dev": ("MuleSoft Certified Developer", "salesforce", ("mulesoft certified developer", "mcd level 1", "mcd - level 1")),
    "sap_assoc": ("SAP Certified Application / Development Associate", "sap", ("sap certified application associate",
                                                                          "sap certified development associate",
                                                                          "sap certified technology associate")),
    "mb_210": ("D365 Sales Functional Consultant (MB-210)", "microsoft", ("mb-210",)),
    "mb_230": ("D365 Customer Service Functional Consultant (MB-230)", "microsoft", ("mb-230",)),
    "mb_240": ("D365 Field Service Functional Consultant (MB-240)", "microsoft", ("mb-240",)),
    "mb_300": ("D365 Finance & Operations Core (MB-300)", "microsoft", ("mb-300",)),
    "mb_310": ("D365 Finance Functional Consultant (MB-310)", "microsoft", ("mb-310",)),
    "mb_330": ("D365 Supply Chain Functional Consultant (MB-330)", "microsoft", ("mb-330",)),
    "mb_500": ("D365 F&O Developer (MB-500)", "microsoft", ("mb-500",)),
    "mb_700": ("D365 F&O Solution Architect (MB-700)", "microsoft", ("mb-700",)),
    "mb_800": ("Business Central Functional Consultant (MB-800)", "microsoft", ("mb-800",)),
    "pl_200": ("Power Platform Functional Consultant (PL-200)", "microsoft", ("pl-200",)),
    "dp_600": ("Fabric Analytics Engineer (DP-600)", "microsoft", ("dp-600",)),
    "dp_900": ("Azure Data Fundamentals (DP-900)", "microsoft", ("dp-900",)),
    "ai_102": ("Azure AI Engineer (AI-102)", "microsoft", ("ai-102",)),
    "az_500": ("Azure Security Engineer (AZ-500)", "microsoft", ("az-500",)),
    "aws_devops_pro": ("AWS DevOps Engineer Professional", "cloud", ("aws certified devops engineer", "aws devops engineer professional")),
    "aws_data_eng": ("AWS Data Engineer / Data Analytics", "cloud", ("aws certified data engineer", "aws certified data analytics", "aws data analytics specialty")),
    "aws_sysops": ("AWS SysOps Administrator", "cloud", ("aws certified sysops", "sysops administrator")),
    "aws_ml": ("AWS Machine Learning", "cloud", ("aws certified machine learning", "aws machine learning specialty")),
    "aws_cp": ("AWS Cloud Practitioner", "cloud", ("aws certified cloud practitioner", "aws cloud practitioner")),
    "gcp_architect": ("GCP Professional Cloud Architect", "cloud", ("professional cloud architect",)),
    "gcp_data_eng": ("GCP Professional Data Engineer", "cloud", ("professional data engineer",)),
    "gcp_ace": ("GCP Associate Cloud Engineer", "cloud", ("associate cloud engineer",)),
    "ckad": ("Certified Kubernetes Application Developer", "cloud", ("ckad", "certified kubernetes application developer")),
    "cks": ("Certified Kubernetes Security Specialist", "cloud", ("cks", "certified kubernetes security")),
    "terraform_assoc": ("HashiCorp Terraform Associate", "cloud", ("terraform associate", "hashicorp certified")),
    "databricks_de": ("Databricks Data Engineer", "data", ("databricks certified data engineer", "databricks certified")),
    "snowpro": ("SnowPro", "data", ("snowpro",)),
    "istqb": ("ISTQB", "qa", ("istqb",)),
    "security_plus": ("CompTIA Security+", "security", ("security+", "security plus")),
    "cism": ("CISM", "security", ("cism",)),
    "ceh": ("CEH", "security", ("ceh", "certified ethical hacker")),
    "safe": ("SAFe", "delivery", ("safe agilist", "safe certified", "safe 5", "safe 6")),
    "itil": ("ITIL", "delivery", ("itil", "itil v4", "itil 4")),
}


# v3 (26 Nov): Workday, Oracle, ServiceNow
CERTIFICATIONS.update({
    "sn_cis_fsm": ("ServiceNow CIS-Field Service Management", "servicenow", ("cis-fsm",)),
    "sn_cis_ea": ("ServiceNow CIS-Event Management", "servicenow", ("cis-em", "cis-event management")),
    "sn_cta": ("ServiceNow Certified Technical Architect", "servicenow", ("servicenow cta", "servicenow certified technical architect")),
    "sn_cma": ("ServiceNow Certified Master Architect", "servicenow", ("certified master architect",)),
    "wd_certified": ("Workday Certified (partner certification)", "workday", ("workday certified", "certified in workday", "workday certification",
                                                                          "workday hcm certified", "workday certified integrations")),
    "wd_pro": ("Workday Pro (customer certification)", "workday", ("workday pro",)),
    "oracle_cloud_ip": ("Oracle Cloud Implementation Professional", "oracle", ("implementation professional", "oracle cloud certified")),
    "oracle_ocp": ("Oracle Certified Professional / Associate (OCP / OCA)", "oracle", ("oracle certified professional", "oracle certified associate",
                                                                                      "oracle ocp", "ocp certified", "oca certified")),
    "oracle_exam": ("Oracle exam code (1Z0-...)", "oracle", ("1z0",)),
    "oci_cert": ("OCI Architect / Foundations", "cloud", ("oci architect", "oci foundations", "oracle cloud infrastructure certified")),
    "netsuite_cert": ("NetSuite certification (Admin / ERP Consultant / SuiteCloud Developer)", "oracle",
                      ("netsuite administrator certified", "netsuite certified", "suitecloud developer", "netsuite erp consultant")),
})

# Specializations (plan: each maps to required skills, related skills and certifications). Keys "platform:Spec".
SPECIALIZATIONS: dict[str, dict[str, list[str]]] = {
    "servicenow:ITSM": {"core": ["sn_itsm"], "related": ["sn_cmdb", "sn_flow", "sn_service_portal", "sn_glide"], "certs": ["sn_csa", "sn_cis_itsm", "itil"]},
    "servicenow:ITOM": {"core": ["sn_itom", "sn_discovery", "sn_service_mapping"], "related": ["sn_cmdb", "sn_csdm", "sn_event_mgmt"],
                        "certs": ["sn_cis_discovery", "sn_cis_sm"]},
    "servicenow:CMDB/CSDM": {"core": ["sn_cmdb", "sn_csdm"], "related": ["sn_discovery", "sn_service_mapping"], "certs": ["sn_cis_discovery"]},
    "servicenow:SecOps": {"core": ["sn_secops"], "related": ["sn_grc", "siem"], "certs": ["sn_cis_vr", "sn_cis_sir"]},
    "servicenow:HAM/SAM": {"core": ["sn_ham", "sn_sam"], "related": ["sn_cmdb", "sn_discovery"], "certs": ["sn_cis_ham", "sn_cis_sam"]},
    "servicenow:HRSD": {"core": ["sn_hrsd"], "related": ["sn_service_portal", "sn_flow"], "certs": ["sn_cis_hr"]},
    "servicenow:CSM": {"core": ["sn_csm"], "related": ["sn_service_portal", "sn_flow"], "certs": ["sn_cis_csm"]},
    "servicenow:SPM": {"core": ["sn_spm"], "related": [], "certs": ["sn_cis_spm"]},
    "servicenow:GRC": {"core": ["sn_grc"], "related": ["sn_secops"], "certs": ["sn_cis_rc"]},
    "salesforce:Sales Cloud": {"core": ["sf_sales_cloud"], "related": ["sf_apex", "sf_lwc", "sf_soql", "sf_cpq"], "certs": ["sf_admin", "sf_sales_consultant"]},
    "salesforce:Service Cloud": {"core": ["sf_service_cloud"], "related": ["sf_apex", "sf_lwc", "sf_experience_cloud"], "certs": ["sf_admin", "sf_service_consultant"]},
    "salesforce:Experience Cloud": {"core": ["sf_experience_cloud"], "related": ["sf_lwc", "sf_apex"], "certs": ["sf_exp_consultant"]},
    "salesforce:Marketing Cloud": {"core": ["sf_marketing_cloud"], "related": ["sf_data_cloud"], "certs": ["sf_mc_email", "sf_mc_consultant"]},
    "salesforce:Revenue Cloud": {"core": ["sf_revenue_cloud", "sf_cpq"], "related": ["sf_apex", "sf_sales_cloud"], "certs": ["sf_cpq_specialist"]},
    "salesforce:Field Service": {"core": ["sf_field_service"], "related": ["sf_service_cloud", "sf_apex"], "certs": ["sf_fs_consultant"]},
    "salesforce:Industries": {"core": ["sf_omnistudio"], "related": ["sf_apex", "sf_lwc"], "certs": ["sf_omnistudio_dev"]},
    "salesforce:Development": {"core": ["sf_apex", "sf_lwc", "sf_soql"], "related": ["sf_aura", "sf_visualforce", "mulesoft"],
                               "certs": ["sf_pd1", "sf_pd2", "sf_js_dev"]},
    "salesforce:Integration": {"core": ["mulesoft"], "related": ["rest_api", "sf_apex"], "certs": ["mulesoft_dev", "sf_integration_architect"]},
    "sap:Finance": {"core": ["sap_fico"], "related": ["sap_s4hana", "sap_ps", "sap_bpc"], "certs": ["sap_assoc"]},
    "sap:Logistics": {"core": ["sap_mm", "sap_sd"], "related": ["sap_pp", "sap_ewm", "sap_wm", "sap_qm", "sap_pm", "sap_tm"], "certs": ["sap_assoc"]},
    "sap:HCM": {"core": ["sap_successfactors", "sap_hcm"], "related": [], "certs": ["sap_assoc"]},
    "sap:Technical": {"core": ["sap_abap"], "related": ["sap_btp", "sap_cap", "sap_fiori", "sap_hana"], "certs": ["sap_assoc"]},
    "sap:Integration": {"core": ["sap_cpi"], "related": ["sap_btp", "mulesoft"], "certs": ["sap_assoc"]},
    "sap:Analytics": {"core": ["sap_bw", "sap_sac"], "related": ["sap_hana", "sap_bpc"], "certs": ["sap_assoc"]},
    "sap:Data": {"core": ["sap_mdg", "sap_data_migration"], "related": ["sap_s4hana"], "certs": ["sap_assoc"]},
    "sap:Planning": {"core": ["sap_ibp"], "related": ["sap_pp", "sap_s4hana"], "certs": ["sap_assoc"]},
    "sap:CX": {"core": ["sap_commerce"], "related": ["sap_btp"], "certs": ["sap_assoc"]},
    "sap:Basis/Security": {"core": ["sap_basis", "sap_security"], "related": ["sap_hana"], "certs": ["sap_assoc"]},
    "microsoft:F&O": {"core": ["d365_fo"], "related": ["x_plus_plus", "power_bi", "azure"], "certs": ["mb_300", "mb_310", "mb_330", "mb_500", "mb_700"]},
    "microsoft:BC": {"core": ["d365_bc"], "related": [], "certs": ["mb_800"]},
    "microsoft:CE": {"core": ["d365_ce", "d365"], "related": ["dataverse", "power_apps", "power_automate", "csharp", "d365_field_service"],
                     "certs": ["mb_210", "mb_230", "mb_240", "pl_200"]},
    "microsoft:Power Platform": {"core": ["power_platform", "power_apps", "power_automate"], "related": ["dataverse", "power_pages", "copilot_studio", "sharepoint"],
                                 "certs": ["pl_200", "pl_400", "pl_600"]},
    "data:Data Engineering": {"core": ["spark", "sql", "etl"], "related": ["databricks", "snowflake", "airflow", "kafka", "dbt", "python", "adf", "aws_glue"],
                              "certs": ["dp_203", "databricks_de", "snowpro", "aws_data_eng", "gcp_data_eng"]},
    "data:Analytics/BI": {"core": ["power_bi", "tableau"], "related": ["sql", "looker", "qlik", "data_modeling"], "certs": ["pl_300"]},
    "cloud:AWS": {"core": ["aws"], "related": ["terraform", "kubernetes", "serverless", "aws_containers"], "certs": ["aws_saa", "aws_dev", "aws_sysops", "aws_devops_pro"]},
    "cloud:Azure": {"core": ["azure"], "related": ["terraform", "kubernetes", "azure_functions", "entra_id"], "certs": ["az_104", "az_204", "az_305", "az_400"]},
    "cloud:GCP": {"core": ["gcp"], "related": ["terraform", "kubernetes"], "certs": ["gcp_architect", "gcp_ace"]},
    "cloud:DevOps": {"core": ["ci_cd", "docker", "kubernetes"], "related": ["terraform", "helm", "argocd", "observability", "ansible", "linux"],
                     "certs": ["cka", "ckad", "terraform_assoc", "az_400", "aws_devops_pro"]},
    "software:Frontend": {"core": ["javascript", "typescript"], "related": ["react", "angular", "vue", "nextjs", "redux", "html_css"], "certs": []},
    "software:Backend Java": {"core": ["java", "spring"], "related": ["hibernate", "microservices", "kafka", "sql", "kotlin"], "certs": []},
    "software:Backend Python": {"core": ["python"], "related": ["django", "fastapi", "flask", "sql", "rest_api"], "certs": []},
    "software:Backend .NET": {"core": ["dotnet", "csharp"], "related": ["azure", "sql", "blazor", "microservices"], "certs": ["az_204"]},
    "software:Backend Node": {"core": ["nodejs"], "related": ["typescript", "graphql", "rest_api", "mongodb"], "certs": []},
    "software:Mobile": {"core": [], "related": ["ios", "android", "react_native", "flutter", "kotlin"], "certs": []},
    "qa:Test Automation": {"core": ["test_automation"], "related": ["selenium", "playwright", "cypress", "appium", "api_testing", "unit_testing"], "certs": ["istqb"]},
    "ai:GenAI": {"core": ["llm"], "related": ["rag", "langchain", "mlops", "python", "nlp"], "certs": ["ai_102", "aws_ml"]},
}


# v3 (26 Nov)
SPECIALIZATIONS.update({
    "servicenow:FSM": {"core": ["sn_fsm"], "related": ["sn_csm", "sn_flow"], "certs": ["sn_cis_fsm"]},
    "workday:HCM": {"core": ["wd_hcm"], "related": ["wd_recruiting", "wd_compensation", "wd_benefits", "wd_absence_time", "wd_talent",
                                                    "wd_security", "wd_reporting"], "certs": ["wd_certified", "wd_pro"]},
    "workday:Payroll": {"core": ["wd_payroll"], "related": ["wd_hcm", "wd_absence_time", "wd_integrations"], "certs": ["wd_certified"]},
    "workday:Financials": {"core": ["wd_financials"], "related": ["wd_reporting", "wd_adaptive", "wd_integrations"], "certs": ["wd_certified"]},
    "workday:Integrations": {"core": ["wd_integrations"], "related": ["wd_reporting", "rest_api", "mulesoft"], "certs": ["wd_certified"]},
    "workday:Reporting": {"core": ["wd_reporting"], "related": ["wd_security", "wd_hcm"], "certs": ["wd_certified", "wd_pro"]},
    "workday:Planning": {"core": ["wd_adaptive"], "related": ["wd_financials"], "certs": ["wd_certified"]},
    "oracle:ERP Finance": {"core": ["oracle_fusion_fin"], "related": ["oracle_fusion", "oracle_ppm", "oracle_reports", "oracle_oic"],
                           "certs": ["oracle_cloud_ip", "oracle_exam"]},
    "oracle:HCM": {"core": ["oracle_fusion_hcm"], "related": ["oracle_fusion", "oracle_reports", "oracle_oic", "peoplesoft"],
                   "certs": ["oracle_cloud_ip", "oracle_exam"]},
    "oracle:SCM": {"core": ["oracle_fusion_scm"], "related": ["oracle_fusion", "oracle_ebs", "oracle_reports"], "certs": ["oracle_cloud_ip", "oracle_exam"]},
    "oracle:EBS": {"core": ["oracle_ebs"], "related": ["oracle_forms", "sql", "oracle_reports"], "certs": ["oracle_ocp", "oracle_exam"]},
    "oracle:EPM": {"core": ["oracle_epm"], "related": ["oracle_fusion_fin", "sql"], "certs": ["oracle_cloud_ip", "oracle_exam"]},
    "oracle:Integration": {"core": ["oracle_oic"], "related": ["rest_api", "oracle_fusion", "sql"], "certs": ["oracle_cloud_ip", "oracle_exam"]},
    "oracle:Database": {"core": ["oracle_dba"], "related": ["sql", "linux", "oci"], "certs": ["oracle_ocp", "oracle_exam", "oci_cert"]},
    "oracle:NetSuite": {"core": ["netsuite"], "related": ["javascript", "rest_api"], "certs": ["netsuite_cert"]},
    "oracle:PeopleSoft": {"core": ["peoplesoft"], "related": ["sql", "oracle_dba"], "certs": ["oracle_exam"]},
    "oracle:JDE": {"core": ["oracle_jde"], "related": ["sql"], "certs": ["oracle_exam"]},
})

BY_ID: dict[str, Skill] = {s.id: s for s in SKILLS}


def _pattern(phrases: tuple[str, ...]) -> re.Pattern:
    """
    Whole-phrase, case-insensitive; phrases may contain . / + # - so plain \\b is not enough.
    A phrase starting with "=" is matched case-sensitively ("=React" finds React, not "react to incidents").
    """
    def alt(p: str) -> str:
        return f"(?-i:{re.escape(p[1:])})" if p.startswith("=") else re.escape(p)

    alts = sorted((alt(p) for p in phrases), key=len, reverse=True)
    return re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(alts) + r")(?![A-Za-z0-9+#])", re.IGNORECASE)


# A match followed by this is ordinary English, not the technology ("React to incidents").
NOT_FOLLOWED_BY: dict[str, re.Pattern] = {
    "react": re.compile(r"\s+(?:to|quickly|accordingly|appropriately|calmly|promptly)\b", re.IGNORECASE),
}

_SKILL_PATTERNS = [(s, _pattern(s.synonyms)) for s in SKILLS]
# Cheap pre-check: a skill's regex only runs when one of its phrases occurs in the lower-cased text (plain substring).
_NEEDLES = {s.id: tuple({p.lstrip("=").lower() for p in s.synonyms}) for s in SKILLS}
_CERT_PATTERNS = [(cid, _pattern(phrases)) for cid, (_, _, phrases) in CERTIFICATIONS.items()]
_CERT_NEEDLES = {cid: tuple({p.lstrip("=").lower() for p in phrases}) for cid, (_, _, phrases) in CERTIFICATIONS.items()}


# "SAP" that is not the software: defense Special Access Program, DOT Substance Abuse Professional (trucking).
DEFENSE_SAP = re.compile(r"special access|\bsap/sar\b|\bsar\b|\bclearance\b|polygraph|ts/sci|\bdod\b|top secret|"
                         r"substance abuse|\bdot\b|\bcdl\b|drug (?:and|&) alcohol|fmcsa|return[- ]to[- ]duty", re.I)


def find_skills(text: str) -> dict[str, str]:
    """{skill_id: the phrase as written} for every ontology skill in the text (context rules applied)."""
    found: dict[str, str] = {}
    low = text.lower()
    for skill, pat in _SKILL_PATTERNS:
        if not any(n in low for n in _NEEDLES[skill.id]):
            continue
        bad = NOT_FOLLOWED_BY.get(skill.id)
        for m in pat.finditer(text):
            if bad is None or not bad.match(text, m.end()):
                found[skill.id] = m.group(0)
                break
    # Defense JDs: "SAP" = Special Access Program (a clearance), not the software, when nothing else of SAP is named.
    if "sap" in found and not any(k.startswith("sap_") for k in found) and DEFENSE_SAP.search(low):
        del found["sap"]
    # Ambiguous words (discovery, apex, glue, cpq ...) only count next to their platform.
    for sid in list(found):
        ctx = BY_ID[sid].needs_context
        if ctx and not any(c in found for c in ctx):
            del found[sid]
    return found


_PATTERN_BY_ID = {s.id: pat for s, pat in _SKILL_PATTERNS}


def match_skill(skill_id: str, text: str):
    """First real match of one skill in the text (re.Match) or None; skips plain-English uses."""
    low = text.lower()
    if not any(n in low for n in _NEEDLES[skill_id]):
        return None
    bad = NOT_FOLLOWED_BY.get(skill_id)
    for m in _PATTERN_BY_ID[skill_id].finditer(text):
        if bad is None or not bad.match(text, m.end()):
            return m
    return None


def find_certifications(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    low = text.lower()
    for cid, pat in _CERT_PATTERNS:
        if not any(n in low for n in _CERT_NEEDLES[cid]):
            continue
        m = pat.search(text)
        if m:
            found[cid] = m.group(0)
    return found


def platforms_of(skill_ids) -> list[str]:
    """Platforms in order of how many skills point at them."""
    counts: dict[str, int] = {}
    for sid in skill_ids:
        p = BY_ID[sid].platform
        counts[p] = counts.get(p, 0) + 1
    return [p for p, _ in sorted(counts.items(), key=lambda kv: -kv[1])]


# ---------------------------------------------------------------- match levels

MATCH_LEVELS = ("exact", "equivalent", "adjacent", "unverified", "missing_mandatory")


def compare_skills(required: list[str], candidate: dict[str, bool]) -> dict[str, dict]:
    """
    For every required skill id: how the candidate covers it.
      candidate = {skill_id: verified?}  (False = claimed on a CV but not checked)
    exact       the same skill, verified
    unverified  the same skill, only claimed
    equivalent  another product that does the same job (CPQ <-> Revenue Cloud, ECC <-> S/4HANA)
    adjacent    a transferable skill (same specialization, or declared adjacent)
    missing_mandatory  none of the above. Same platform, other specialization is still missing
                (ITOM Discovery required, ITSM only = missing_mandatory), noted as platform_overlap.
    """
    out: dict[str, dict] = {}
    for rid in required:
        req = BY_ID.get(rid)
        if rid in candidate:
            out[rid] = {"level": "exact" if candidate[rid] else "unverified", "via": rid}
            continue
        if req is None:
            out[rid] = {"level": "missing_mandatory", "via": None}
            continue
        eq = next((c for c in candidate if c in req.equivalent or rid in BY_ID.get(c, req).equivalent), None)
        if eq:
            out[rid] = {"level": "equivalent", "via": eq}
            continue
        adj = next(
            (c for c in candidate if c in BY_ID and (
                c in req.adjacent or rid in BY_ID[c].adjacent
                or (req.spec is not None and BY_ID[c].spec == req.spec and BY_ID[c].platform == req.platform)
            )),
            None,
        )
        if adj:
            out[rid] = {"level": "adjacent", "via": adj}
            continue
        overlap = any(c in BY_ID and BY_ID[c].platform == req.platform for c in candidate)
        out[rid] = {"level": "missing_mandatory", "via": None, "platform_overlap": overlap}
    return out


# ---------------------------------------------------------------- review export (for the team; no database)

REVIEW_PLATFORMS = ("servicenow", "salesforce", "sap", "workday", "oracle", "microsoft")
REVIEW_COLUMNS = ("platform", "specialization", "kind", "role_in_spec", "id", "label", "phrases_matched_in_jd", "equivalent", "adjacent",
                  "only_counts_with", "review_status", "reviewer_notes")


def review_rows(platforms=REVIEW_PLATFORMS) -> list[dict]:
    """One row per skill / certification per specialization it belongs to (or "(none)"), for a human check."""
    places: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for key, spec in SPECIALIZATIONS.items():
        for role, kind in (("core", "skill"), ("related", "skill"), ("certs", "cert")):
            for item in spec[role]:
                places.setdefault((kind, item), []).append((key, "cert" if role == "certs" else role))
    rows = []
    for s in SKILLS:
        own = [(k, r) for k, r in places.get(("skill", s.id), []) if k.split(":")[0] == s.platform] or \
              ([(f"{s.platform}:{s.spec}", "core")] if s.spec else [("(none)", "")])
        for key, role in own:
            rows.append({"platform": s.platform, "specialization": key.split(":", 1)[-1], "kind": "skill", "role_in_spec": role, "id": s.id,
                         "label": s.label, "phrases_matched_in_jd": " | ".join(p.lstrip("=") for p in s.synonyms),
                         "equivalent": " | ".join(s.equivalent), "adjacent": " | ".join(s.adjacent),
                         "only_counts_with": " | ".join(s.needs_context), "review_status": "", "reviewer_notes": ""})
    for cid, (label, platform, phrases) in CERTIFICATIONS.items():
        own = [(k, r) for k, r in places.get(("cert", cid), []) if k.split(":")[0] == platform] or [("(none)", "")]
        for key, role in own:
            rows.append({"platform": platform, "specialization": key.split(":", 1)[-1], "kind": "cert", "role_in_spec": role, "id": cid,
                         "label": label, "phrases_matched_in_jd": " | ".join(phrases), "equivalent": "", "adjacent": "",
                         "only_counts_with": "", "review_status": "", "reviewer_notes": ""})
    order = {p: i for i, p in enumerate(platforms)}
    rows = [r for r in rows if r["platform"] in order]
    rank = {"core": 0, "related": 1, "cert": 2, "": 3}
    rows.sort(key=lambda r: (order[r["platform"]], r["specialization"] == "(none)", r["specialization"], r["kind"] == "cert",
                             rank[r["role_in_spec"]], r["id"]))
    return rows
