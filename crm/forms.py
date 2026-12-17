from django import forms

from .models import DEFAULT_WEIGHTS, WEIGHT_LABELS, ICPProfile, Prospect, ProspectContact
from .utils import normalize_domain, normalize_url


class ICPForm(forms.ModelForm):
    class Meta:
        model = ICPProfile
        exclude = ("user", "weights", "is_default", "created_at", "updated_at")
        labels = {"name": "Name this profile", "business_name": "Your business name", "offering": "What do you sell?", "industry": "Your own industry",
                  "target_industries": "Which industries do you sell to?", "geographic_market": "Where are your customers?", "business_size": "How big are they?",
                  "company_stage": "What stage are they at?", "customer_type": "What kind of customer?", "decision_maker_roles": "Who makes the buying decision?",
                  "revenue_range": "Their yearly revenue (if you know)", "problems_solved": "What problems do you solve?", "pain_points": "What problems do your customers complain about?",
                  "preferred_characteristics": "Anything that makes a company a great fit?", "keywords": "Words that describe them", "excluded_industries": "Industries to skip",
                  "excluded_company_types": "Types of company to skip", "additional_instructions": "Anything else the AI should know?"}
        help_texts = {
            "name": "Just a label for you, like “UK clinics”.",
            "offering": "In plain words: what it is and what it does.",
            "target_industries": "One per line or separated by commas, e.g. freight, logistics.",
            "geographic_market": "A country, city or region, e.g. United Kingdom.",
            "excluded_industries": "Companies in these industries are never marked a good fit.",
            "keywords": "Optional. Helps the search find the right companies.",
            "pain_points": "These are looked for in each company's public text.",
            "customer_type": "e.g. B2B, B2C, SaaS, agency.",
            "decision_maker_roles": "e.g. Head of Operations, Founder.",
        }
        widgets = {f: forms.Textarea(attrs={"rows": 3}) for f in
                   ["offering", "target_industries", "decision_maker_roles", "problems_solved", "pain_points",
                    "preferred_characteristics", "excluded_industries", "excluded_company_types", "keywords",
                    "additional_instructions"]}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for key in DEFAULT_WEIGHTS:
            self.fields[f"w_{key}"] = forms.IntegerField(
                label=WEIGHT_LABELS[key], min_value=0, max_value=100, required=False,
                initial=(self.instance.weights.get(key) if self.instance and self.instance.pk else DEFAULT_WEIGHTS[key]),
                widget=forms.NumberInput(attrs={"type": "range", "min": 0, "max": 100, "step": 5}))

    def clean(self):
        data = super().clean()
        w = {k: (data.get(f"w_{k}") if data.get(f"w_{k}") is not None else DEFAULT_WEIGHTS[k]) for k in DEFAULT_WEIGHTS}
        if sum(w.values()) == 0:
            raise forms.ValidationError("At least one scoring weight must be above zero.")
        data["weights_dict"] = w
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.weights = self.cleaned_data["weights_dict"]
        if commit:
            obj.save()
        return obj


class ProspectForm(forms.ModelForm):
    class Meta:
        model = Prospect
        fields = ("name", "website", "industry", "location", "description", "employee_range", "priority")
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.user = user

    def clean_website(self):
        w = self.cleaned_data.get("website", "")
        return normalize_url(w) if w else ""

    def clean(self):
        data = super().clean()
        dom = normalize_domain(data.get("website", ""))
        if dom and self.user:
            dup = Prospect.objects.filter(user=self.user, domain=dom).exclude(pk=self.instance.pk).first()
            if dup:
                self.add_error("website", f"Already in your list as “{dup.name}”.")
        return data


class ContactForm(forms.ModelForm):
    class Meta:
        model = ProspectContact
        fields = ("name", "role", "department", "email", "phone", "linkedin_url", "source_url", "notes")

    def clean(self):
        data = super().clean()
        if not any(data.get(k) for k in ("name", "email", "phone", "linkedin_url")):
            raise forms.ValidationError("Enter at least a name, email, phone or LinkedIn URL.")
        return data


class WebDiscoveryForm(forms.Form):
    icp = forms.ModelChoiceField(queryset=ICPProfile.objects.none(), label="Which ideal customer?", empty_label=None)
    industry = forms.CharField(required=False, max_length=120)
    location = forms.CharField(required=False, max_length=120)
    company_size = forms.CharField(required=False, max_length=80, label="Company size")
    business_type = forms.CharField(required=False, max_length=120, label="Business type")
    keywords = forms.CharField(required=False, max_length=200)
    decision_maker_role = forms.CharField(required=False, max_length=120, label="Decision-maker role")
    description = forms.CharField(required=False, max_length=400, label="Business description", widget=forms.Textarea(attrs={"rows": 2}))
    instructions = forms.CharField(required=False, max_length=400, label="Custom search instructions", widget=forms.Textarea(attrs={"rows": 2}))
    max_prospects = forms.IntegerField(min_value=3, max_value=20, initial=8, label="How many companies?")

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.fields["icp"].queryset = ICPProfile.objects.filter(user=user)


class WebsiteForm(forms.Form):
    icp = forms.ModelChoiceField(queryset=ICPProfile.objects.none(), required=False, label="Which ideal customer? (optional)")
    url = forms.URLField(label="Company website", assume_scheme="https")

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.fields["icp"].queryset = ICPProfile.objects.filter(user=user)
