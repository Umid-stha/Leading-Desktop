import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  AcademicCapIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  BoltIcon,
  BriefcaseIcon,
  CameraIcon,
  CheckCircleIcon,
  DocumentTextIcon,
  ExclamationTriangleIcon,
  HeartIcon,
  IdentificationIcon,
  LanguageIcon,
  LightBulbIcon,
  PlusIcon,
  SwatchIcon,
  UserIcon,
} from "@heroicons/react/24/outline";
import { invoke } from "@tauri-apps/api/core";
import {
  chooseSavePath,
  pickFile,
  saveDroppedFile,
  type PickedFile,
} from "../lib/bridge";
import { enqueueJob, useJobs } from "../lib/jobQueue";

const emptyLanguageLevel = () => ({
  language: "",
  listening: "",
  reading: "",
  writing: "",
  spokenProduction: "",
  spokenInteraction: "",
});

const emptyEducation = () => ({ degree: "", institute: "", country: "" });

const createInitialFormDataBase = () => ({
  name: "",
  profession: "",
  profile: "",
  template: "europa" as "europa" | "europass" | "minimal",
  dob: "",
  fatherName: "",
  birthPlace: "",
  motherName: "",
  nationality: "",
  gender: "",
  maritalStatus: "",
  religion: "",
  languages: "",
  motherTongue: "",
  languageLevels: [emptyLanguageLevel()],
  address: "",
  phone: "",
  whatsapp: "",
  email: "",
  linkedin: "",
  educations: [emptyEducation()],
  experiences: [
    {
      company: "",
      from: "",
      to: "",
      role: "",
      responsibilities: "",
    },
  ],
  skills: [""],
  height: "",
  weight: "",
  bloodGroup: "",
  medicalHistory: "",
  passportNumber: "",
  issueAddress: "",
  issueDate: "",
  expiryDate: "",
  image: null as PickedFile | null,
  addLogo: false,
});

type CVFormData = ReturnType<typeof createInitialFormDataBase>;

const createInitialFormData = (options?: { preserveStyle?: boolean; from?: CVFormData }) => {
  const base = createInitialFormDataBase();
  if (options?.preserveStyle && options.from) {
    base.template = options.from.template;
    base.addLogo = options.from.addLogo;
  }
  return base;
};

const CV_TEMPLATES = [
  {
    id: "europa",
    name: "Europa",
    description: "Modern light-blue sidebar. Compact, friendly and easy to scan.",
  },
  {
    id: "europass",
    name: "Europass Classic",
    description: "Two-column Europass layout with the full CEFR language table.",
  },
  {
    id: "minimal",
    name: "Minimal",
    description: "Clean single-column layout that reads well in ATS software.",
  },
] as const;

const CVGen = () => {
  const [addImage, setAddImage] = useState(false);
  const [formData, setFormData] = useState(createInitialFormData);
  const [showModal, setShowModal] = useState(false);
  const [showPostSubmitModal, setShowPostSubmitModal] = useState(false);
  const [outputPath, setOutputPath] = useState("");
  const [activeSection, setActiveSection] = useState("basic");
  const [error, setError] = useState("");
  const [queuedMessage, setQueuedMessage] = useState("");
  const [submittedJobId, setSubmittedJobId] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const jobs = useJobs();

  const submittedJob = jobs.find((job) => job.id === submittedJobId);

  useEffect(() => {
    if (!submittedJob) return;

    if (submittedJob.status === "completed") {
      setOutputPath(submittedJob.output ?? "");
      setShowModal(true);
      setSubmittedJobId(null);
    } else if (submittedJob.status === "failed") {
      setError(submittedJob.error || "CV generation failed.");
      setSubmittedJobId(null);
    }
  }, [submittedJob]);

  const handleChange = (
    e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>
  ) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));
  };

  const handleSkillChange = (index: number, value: string) => {
    const updatedSkills = [...formData.skills];
    updatedSkills[index] = value;
    setFormData({ ...formData, skills: updatedSkills });
  };

  const addSkill = () => {
    setFormData({ ...formData, skills: [...formData.skills, ""] });
  };

  const removeSkill = (index: number) => {
    const updatedSkills = formData.skills.filter((_, idx) => idx !== index);
    setFormData({ ...formData, skills: updatedSkills });
  };

  const handleLanguageLevelChange = (
    index: number,
    field: keyof (typeof formData.languageLevels)[0],
    value: string
  ) => {
    const updated = [...formData.languageLevels];
    updated[index] = { ...updated[index], [field]: value };
    setFormData({ ...formData, languageLevels: updated });
  };

  const addLanguageLevel = () => {
    setFormData({
      ...formData,
      languageLevels: [...formData.languageLevels, emptyLanguageLevel()],
    });
  };

  const removeLanguageLevel = (index: number) => {
    const updated = formData.languageLevels.filter((_, idx) => idx !== index);
    setFormData({
      ...formData,
      languageLevels: updated.length ? updated : [emptyLanguageLevel()],
    });
  };

  const addExperience = () => {
    setFormData({
      ...formData,
      experiences: [
        ...formData.experiences,
        { company: "", from: "", to: "", role: "", responsibilities: "" },
      ],
    });
  };

  const removeExperience = (index: number) => {
    const updatedExperiences = formData.experiences.filter((_, idx) => idx !== index);
    setFormData({ ...formData, experiences: updatedExperiences });
  };

  const handleExperienceChange = (
    index: number,
    field: keyof (typeof formData.experiences)[0],
    value: string
  ) => {
    const updated = [...formData.experiences];
    updated[index][field] = value;
    setFormData({ ...formData, experiences: updated });
  };

  const addEducation = () => {
    setFormData({
      ...formData,
      educations: [...formData.educations, emptyEducation()],
    });
  };

  const removeEducation = (index: number) => {
    const updated = formData.educations.filter((_, idx) => idx !== index);
    setFormData({ ...formData, educations: updated.length ? updated : [emptyEducation()] });
  };

  const handleEducationChange = (
    index: number,
    field: keyof (typeof formData.educations)[0],
    value: string
  ) => {
    const updated = [...formData.educations];
    updated[index] = { ...updated[index], [field]: value };
    setFormData({ ...formData, educations: updated });
  };

  const handleImageUpload = async (e: ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files?.[0];
    if (!selected) return;
    try {
      const picked = await saveDroppedFile(selected);
      setFormData((prev) => ({ ...prev, image: picked }));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleImagePick = async () => {
    try {
      const picked = await pickFile("image");
      if (picked) {
        setFormData((prev) => ({ ...prev, image: picked }));
        setError("");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const sections = [
    { id: "basic", label: "Basic Info", icon: <UserIcon className="h-4 w-4" /> },
    { id: "profile", label: "Profile & Contact", icon: <IdentificationIcon className="h-4 w-4" /> },
    { id: "education", label: "Education", icon: <AcademicCapIcon className="h-4 w-4" /> },
    { id: "experience", label: "Experience", icon: <BriefcaseIcon className="h-4 w-4" /> },
    { id: "skills", label: "Skills", icon: <BoltIcon className="h-4 w-4" /> },
    { id: "languages", label: "Languages", icon: <LanguageIcon className="h-4 w-4" /> },
    { id: "physical", label: "Physical", icon: <HeartIcon className="h-4 w-4" /> },
    { id: "documents", label: "Documents", icon: <DocumentTextIcon className="h-4 w-4" /> },
    { id: "style", label: "Style", icon: <SwatchIcon className="h-4 w-4" /> },
  ] as const;

  const currentIndex = sections.findIndex((s) => s.id === activeSection);
  const isLastSection = currentIndex === sections.length - 1;

  const goNextSection = () => {
    if (currentIndex < sections.length - 1) {
      setActiveSection(sections[currentIndex + 1].id);
    }
  };

  const goPrevSection = () => {
    if (currentIndex > 0) {
      setActiveSection(sections[currentIndex - 1].id);
    }
  };

  const handleFormKeyDown = (e: KeyboardEvent<HTMLFormElement>) => {
    if (e.key !== "Enter") return;
    const target = e.target as HTMLElement;
    if (target.tagName === "TEXTAREA") return;
    if (target.tagName === "BUTTON") return;
    if (target.getAttribute("type") === "submit") return;

    e.preventDefault();
    const form = formRef.current;
    if (!form) return;
    const focusable = Array.from(
      form.querySelectorAll<HTMLElement>(
        'input:not([type="hidden"]):not([type="file"]):not([disabled]), select:not([disabled]), textarea:not([disabled])'
      )
    ).filter((el) => el.offsetParent !== null);

    const idx = focusable.indexOf(target);
    if (idx >= 0 && idx < focusable.length - 1) {
      focusable[idx + 1].focus();
    } else if (idx === focusable.length - 1 && !isLastSection) {
      goNextSection();
      requestAnimationFrame(() => {
        const next = form.querySelectorAll<HTMLElement>(
          'input:not([type="hidden"]):not([type="file"]):not([disabled]), select:not([disabled]), textarea:not([disabled])'
        );
        const visible = Array.from(next).filter((el) => el.offsetParent !== null);
        visible[0]?.focus();
      });
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setQueuedMessage("");

    const requiredFields: Array<[string, string]> = [
      ["Full name", formData.name],
      ["Desired profession", formData.profession],
      ["Date of birth", formData.dob],
      ["Gender", formData.gender],
      ["Father's name", formData.fatherName],
      ["Mother's name", formData.motherName],
      ["Nationality", formData.nationality],
      ["Other languages", formData.languages],
      ["Education degree", formData.educations[0]?.degree || ""],
    ];
    const missing = requiredFields
      .filter(([, value]) => !value.trim())
      .map(([label]) => label);
    if (missing.length) {
      setError(`Please complete the required fields first: ${missing.join(", ")}.`);
      setActiveSection("basic");
      return;
    }

    try {
      const baseName = (formData.name.trim() || "CV").replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim();
      const defaultName = baseName.toLowerCase() === "cv"
        ? "CV.pdf"
        : (/\.pdf$/i.test(baseName) ? baseName : `${baseName} CV.pdf`);
      const output = await chooseSavePath(defaultName);
      if (!output) return;

      const payload: Record<string, unknown> = { output };
      Object.entries(formData).forEach(([key, value]) => {
        if (key === "experiences" || key === "skills" || key === "languageLevels" || key === "educations") {
          payload[key] = value;
        } else if (key === "image") {
          payload.image = value ? (value as PickedFile).path : null;
        } else {
          payload[key] = value;
        }
      });

      // Backward-compatible single education fields for the Python renderer.
      const firstEdu = formData.educations[0] || { degree: "", institute: "", country: "" };
      payload.education = firstEdu.degree || "";
      payload.education_institute = firstEdu.institute || "";
      payload.education_country = firstEdu.country || "";

      const title = `CV · ${formData.name.trim() || "Untitled"}`;
      const jobId = enqueueJob({
        kind: "cv",
        title,
        command: "cv",
        payload,
      });

      setSubmittedJobId(jobId);
      setQueuedMessage(`${title} was added to the queue.`);
      setShowPostSubmitModal(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const inputClass =
    "w-full px-4 py-3 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all duration-200";
  const labelClass = "block text-sm font-medium text-gray-700 mb-2";

  const renderSection = () => {
    switch (activeSection) {
      case "basic":
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className={labelClass}>Full Name *</label>
                <input type="text" name="name" value={formData.name} onChange={handleChange} className={inputClass} placeholder="Enter full name" required />
              </div>
              <div>
                <label className={labelClass}>Desired Profession *</label>
                <input type="text" name="profession" value={formData.profession} onChange={handleChange} className={inputClass} placeholder="Desired profession" required />
              </div>
              <div>
                <label className={labelClass}>Date of Birth *</label>
                <input type="date" name="dob" value={formData.dob} onChange={handleChange} className={inputClass} required />
              </div>
              <div>
                <label className={labelClass}>Gender *</label>
                <select name="gender" value={formData.gender} onChange={handleChange} className={inputClass} required>
                  <option value="">Select gender</option>
                  <option value="Male">Male</option>
                  <option value="Female">Female</option>
                  <option value="Other">Other</option>
                </select>
              </div>
              <div>
                <label className={labelClass}>Father's Name *</label>
                <input type="text" name="fatherName" value={formData.fatherName} onChange={handleChange} className={inputClass} placeholder="Father's full name" required />
              </div>
              <div>
                <label className={labelClass}>Mother's Name *</label>
                <input type="text" name="motherName" value={formData.motherName} onChange={handleChange} className={inputClass} placeholder="Mother's full name" required />
              </div>
              <div>
                <label className={labelClass}>Nationality *</label>
                <input type="text" name="nationality" value={formData.nationality} onChange={handleChange} className={inputClass} placeholder="Nationality" required />
              </div>
              <div>
                <label className={labelClass}>Birth Place</label>
                <input type="text" name="birthPlace" value={formData.birthPlace} onChange={handleChange} className={inputClass} placeholder="Place of birth" />
              </div>
              <div>
                <label className={labelClass}>Marital Status</label>
                <select name="maritalStatus" value={formData.maritalStatus} onChange={handleChange} className={inputClass}>
                  <option value="">Select status</option>
                  <option value="Single">Single</option>
                  <option value="Married">Married</option>
                  <option value="Divorced">Divorced</option>
                  <option value="Widowed">Widowed</option>
                </select>
              </div>
              <div>
                <label className={labelClass}>Religion</label>
                <input type="text" name="religion" value={formData.religion} onChange={handleChange} className={inputClass} placeholder="e.g., Hindu" />
              </div>
            </div>
          </div>
        );

      case "profile":
        return (
          <div className="space-y-6">
            <div>
              <label className={labelClass}>About Me / Profile Summary</label>
              <textarea
                name="profile"
                value={formData.profile}
                onChange={handleChange}
                rows={4}
                className={inputClass}
                placeholder="A short summary of your experience, strengths and goals."
              />
              <p className="mt-2 text-xs text-gray-500">
                Shown as the "About me" section on the CV.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className={labelClass}>Phone</label>
                <input type="tel" name="phone" value={formData.phone} onChange={handleChange} className={inputClass} placeholder="(+977) 98XXXXXXXX" />
              </div>
              <div>
                <label className={labelClass}>WhatsApp</label>
                <input type="tel" name="whatsapp" value={formData.whatsapp} onChange={handleChange} className={inputClass} placeholder="+977 98XXXXXXXX" />
              </div>
              <div>
                <label className={labelClass}>Email</label>
                <input type="email" name="email" value={formData.email} onChange={handleChange} className={inputClass} placeholder="name@example.com" />
              </div>
              <div>
                <label className={labelClass}>LinkedIn</label>
                <input type="text" name="linkedin" value={formData.linkedin} onChange={handleChange} className={inputClass} placeholder="linkedin.com/in/username" />
              </div>
            </div>

            <div>
              <label className={labelClass}>Address</label>
              <input type="text" name="address" value={formData.address} onChange={handleChange} className={inputClass} placeholder="Street, city, country" />
            </div>
          </div>
        );

      case "education":
        return (
          <div className="space-y-6">
            {formData.educations.map((edu, index) => (
              <div key={index} className="border border-gray-200 rounded-lg p-6 bg-gray-50">
                <div className="flex justify-between items-center mb-4">
                  <h3 className="text-base font-semibold text-gray-900">Education #{index + 1}</h3>
                  {formData.educations.length > 1 && (
                    <button type="button" onClick={() => removeEducation(index)} className="text-red-600 hover:text-red-700 text-sm font-medium">
                      Remove
                    </button>
                  )}
                </div>

                <div className="space-y-4">
                  <div>
                    <label className={labelClass}>Education Degree {index === 0 ? "*" : "(optional)"}</label>
                    <input
                      type="text"
                      value={edu.degree}
                      onChange={(e) => handleEducationChange(index, "degree", e.target.value)}
                      className={inputClass}
                      placeholder="Degree or qualification"
                      required={index === 0}
                    />
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className={labelClass}>Institute/University Name</label>
                      <input
                        type="text"
                        value={edu.institute}
                        onChange={(e) => handleEducationChange(index, "institute", e.target.value)}
                        className={inputClass}
                        placeholder="Name of institution"
                      />
                    </div>
                    <div>
                      <label className={labelClass}>Education Country</label>
                      <input
                        type="text"
                        value={edu.country}
                        onChange={(e) => handleEducationChange(index, "country", e.target.value)}
                        className={inputClass}
                        placeholder="Country where you studied"
                      />
                    </div>
                  </div>
                </div>
              </div>
            ))}

            <button type="button" onClick={addEducation} className="w-full py-3 border-2 border-dashed border-gray-300 rounded-lg text-gray-600 hover:border-primary hover:text-primary transition-all duration-200 flex items-center justify-center gap-2 font-medium">
              <PlusIcon className="h-5 w-5" />
              Add Another Education
            </button>
          </div>
        );

      case "experience":
        return (
          <div className="space-y-6">
            {formData.experiences.map((exp, expIndex) => (
              <div key={expIndex} className="border border-gray-200 rounded-lg p-6 bg-gray-50">
                <div className="flex justify-between items-center mb-4">
                  <h3 className="text-base font-semibold text-gray-900">Experience #{expIndex + 1}</h3>
                  {formData.experiences.length > 1 && (
                    <button type="button" onClick={() => removeExperience(expIndex)} className="text-red-600 hover:text-red-700 text-sm font-medium">
                      Remove
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
                  <div>
                    <label className={labelClass}>Company *</label>
                    <input type="text" placeholder="Company name" value={exp.company} onChange={(e) => handleExperienceChange(expIndex, "company", e.target.value)} className={inputClass} required />
                  </div>
                  <div>
                    <label className={labelClass}>Role *</label>
                    <input type="text" placeholder="Position" value={exp.role} onChange={(e) => handleExperienceChange(expIndex, "role", e.target.value)} className={inputClass} required />
                  </div>
                  <div>
                    <label className={labelClass}>From Date</label>
                    <input type="date" value={exp.from} onChange={(e) => handleExperienceChange(expIndex, "from", e.target.value)} className={inputClass} />
                  </div>
                  <div>
                    <label className={labelClass}>To Date</label>
                    <input type="date" value={exp.to} onChange={(e) => handleExperienceChange(expIndex, "to", e.target.value)} className={inputClass} />
                  </div>
                </div>

                <div>
                  <label className={labelClass}>Responsibilities</label>
                  <textarea
                    name="responsibilities"
                    value={exp.responsibilities}
                    onChange={(e) => handleExperienceChange(expIndex, "responsibilities", e.target.value)}
                    rows={4}
                    className={inputClass}
                    placeholder="Describe responsibilities. Separate points with '. ' for listing."
                  />
                </div>
              </div>
            ))}

            <button type="button" onClick={addExperience} className="w-full py-3 border-2 border-dashed border-gray-300 rounded-lg text-gray-600 hover:border-primary hover:text-primary transition-all duration-200 flex items-center justify-center gap-2 font-medium">
              <PlusIcon className="h-5 w-5" />
              Add Another Experience
            </button>
          </div>
        );

      case "skills":
        return (
          <div className="space-y-4">
            {formData.skills.map((skill, idx) => (
              <div key={idx} className="flex gap-2">
                <input
                  type="text"
                  placeholder="Enter a skill"
                  value={skill}
                  onChange={(e) => handleSkillChange(idx, e.target.value)}
                  className={inputClass}
                />
                {formData.skills.length > 1 && (
                  <button type="button" onClick={() => removeSkill(idx)} className="px-4 py-3 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-colors duration-200 text-sm font-medium">
                    Remove
                  </button>
                )}
              </div>
            ))}

            <button type="button" onClick={addSkill} className="w-full py-3 border-2 border-dashed border-gray-300 rounded-lg text-gray-600 hover:border-primary hover:text-primary transition-all duration-200 flex items-center justify-center gap-2 font-medium">
              <PlusIcon className="h-5 w-5" />
              Add Another Skill
            </button>
          </div>
        );

      case "languages":
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className={labelClass}>Mother Tongue</label>
                <input type="text" name="motherTongue" value={formData.motherTongue} onChange={handleChange} className={inputClass} placeholder="e.g., Nepali" />
              </div>
              <div>
                <label className={labelClass}>Other Languages *</label>
                <input type="text" name="languages" value={formData.languages} onChange={handleChange} className={inputClass} placeholder="English, Hindi" required />
              </div>
            </div>

            <div className="border-t border-gray-200 pt-6">
              <div className="mb-4">
                <h3 className="text-base font-semibold text-gray-900">CEFR Language Levels</h3>
                <p className="text-sm text-gray-600">
                  Optional. A1 is beginner and C2 is fluent.
                </p>
              </div>

              <div className="space-y-4">
                {formData.languageLevels.map((level, index) => (
                  <div key={index} className="border border-gray-200 rounded-lg p-4 bg-gray-50">
                    <div className="flex justify-between items-center mb-3 gap-3">
                      <input
                        type="text"
                        value={level.language}
                        onChange={(e) => handleLanguageLevelChange(index, "language", e.target.value)}
                        className={inputClass}
                        placeholder="Language (e.g., English)"
                      />
                      {formData.languageLevels.length > 1 && (
                        <button
                          type="button"
                          onClick={() => removeLanguageLevel(index)}
                          className="px-4 py-3 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-colors duration-200 text-sm font-medium"
                        >
                          Remove
                        </button>
                      )}
                    </div>
                    <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                      {(
                        [
                          ["listening", "Listening"],
                          ["reading", "Reading"],
                          ["writing", "Writing"],
                          ["spokenProduction", "Spoken prod."],
                          ["spokenInteraction", "Spoken inter."],
                        ] as const
                      ).map(([field, label]) => (
                        <div key={field}>
                          <label className="block text-xs font-medium text-gray-600 mb-1">{label}</label>
                          <select
                            value={level[field]}
                            onChange={(e) => handleLanguageLevelChange(index, field, e.target.value)}
                            className="w-full px-2 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-primary/30 focus:border-primary transition-all duration-200 text-sm"
                          >
                            <option value="">-</option>
                            {["A1", "A2", "B1", "B2", "C1", "C2"].map((cefr) => (
                              <option key={cefr} value={cefr}>{cefr}</option>
                            ))}
                          </select>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>

              <button type="button" onClick={addLanguageLevel} className="mt-4 w-full py-3 border-2 border-dashed border-gray-300 rounded-lg text-gray-600 hover:border-primary hover:text-primary transition-all duration-200 flex items-center justify-center gap-2 font-medium">
                <PlusIcon className="h-5 w-5" />
                Add Another Language
              </button>
            </div>
          </div>
        );

      case "physical":
        return (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div>
              <label className={labelClass}>Height</label>
              <input type="text" name="height" value={formData.height} onChange={handleChange} className={inputClass} placeholder="e.g., 172 cm" />
            </div>
            <div>
              <label className={labelClass}>Weight</label>
              <input type="text" name="weight" value={formData.weight} onChange={handleChange} className={inputClass} placeholder="e.g., 68 kg" />
            </div>
            <div>
              <label className={labelClass}>Blood Group</label>
              <select name="bloodGroup" value={formData.bloodGroup} onChange={handleChange} className={inputClass}>
                <option value="">Select blood group</option>
                <option value="A+">A+</option>
                <option value="A-">A-</option>
                <option value="B+">B+</option>
                <option value="B-">B-</option>
                <option value="AB+">AB+</option>
                <option value="AB-">AB-</option>
                <option value="O+">O+</option>
                <option value="O-">O-</option>
              </select>
            </div>
            <div>
              <label className={labelClass}>Medical History</label>
              <input type="text" name="medicalHistory" value={formData.medicalHistory} onChange={handleChange} className={inputClass} placeholder="Any medical conditions" />
            </div>
          </div>
        );

      case "documents":
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className={labelClass}>Passport Number</label>
                <input type="text" name="passportNumber" value={formData.passportNumber} onChange={handleChange} className={inputClass} placeholder="Passport number" />
              </div>
              <div>
                <label className={labelClass}>Issue Place</label>
                <input type="text" name="issueAddress" value={formData.issueAddress} onChange={handleChange} className={inputClass} placeholder="Where it was issued" />
              </div>
              <div>
                <label className={labelClass}>Issue Date</label>
                <input type="date" name="issueDate" value={formData.issueDate} onChange={handleChange} className={inputClass} />
              </div>
              <div>
                <label className={labelClass}>Expiry Date</label>
                <input type="date" name="expiryDate" value={formData.expiryDate} onChange={handleChange} className={inputClass} />
              </div>
            </div>

            <div className="border-t border-gray-200 pt-6 space-y-4">
              <label className="flex items-center gap-3 text-sm font-medium text-gray-700">
                <input
                  type="checkbox"
                  checked={addImage}
                  onChange={(e) => {
                    setAddImage(e.target.checked);
                    if (!e.target.checked) {
                      setFormData({ ...formData, image: null });
                    }
                  }}
                  className="h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
                />
                Add profile photo
              </label>

              {addImage && (
                <div
                  className="bg-gray-50 border-2 border-dashed border-gray-300 rounded-lg p-6 hover:border-primary transition-all duration-200"
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={async (e) => {
                    e.preventDefault();
                    const selected = e.dataTransfer.files[0];
                    if (!selected) return;
                    try {
                      const picked = await saveDroppedFile(selected);
                      setFormData((prev) => ({ ...prev, image: picked }));
                      setError("");
                    } catch (err) {
                      setError(err instanceof Error ? err.message : String(err));
                    }
                  }}
                >
                  <input type="file" accept="image/*" onChange={handleImageUpload} className="hidden" id="image-upload" />
                  {!formData.image ? (
                    <button type="button" onClick={handleImagePick} className="cursor-pointer block text-center w-full">
                      <div className="mb-3 flex justify-center text-gray-400"><CameraIcon className="h-10 w-10" /></div>
                      <h3 className="text-base font-semibold text-gray-900 mb-2">Profile Photo</h3>
                      <p className="text-sm text-gray-600 mb-2">Click to upload or drag and drop</p>
                      <p className="text-xs text-gray-500">Recommended: square image</p>
                    </button>
                  ) : (
                    <div className="text-center">
                      <div className="mb-3 flex justify-center"><CheckCircleIcon className="h-10 w-10 text-green-600" /></div>
                      <p className="text-sm text-gray-600 mb-3 truncate px-4">{formData.image.name}</p>
                      <div className="flex gap-2 justify-center">
                        <button type="button" onClick={handleImagePick} className="px-4 py-2 bg-primary text-white rounded-lg hover:bg-primary/90 transition-colors duration-200 text-sm font-medium">Change</button>
                        <button type="button" onClick={() => setFormData((prev) => ({ ...prev, image: null }))} className="px-4 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-colors duration-200 text-sm font-medium">Remove</button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        );

      case "style":
        return (
          <div className="space-y-6">
            <div>
              <h3 className="text-base font-semibold text-gray-900 mb-1">CV Layout</h3>
              <p className="text-sm text-gray-600 mb-4">
                Choose the look you want. All layouts include the Europass branding and the same information.
              </p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {CV_TEMPLATES.map((template) => {
                  const selected = formData.template === template.id;
                  return (
                    <button
                      key={template.id}
                      type="button"
                      onClick={() =>
                        setFormData((prev) => ({ ...prev, template: template.id }))
                      }
                      className={`text-left rounded-xl border-2 p-4 transition-all duration-200 ${
                        selected
                          ? "border-primary bg-primary/5 ring-2 ring-primary/20"
                          : "border-gray-200 hover:border-primary/50"
                      }`}
                    >
                      <div className="flex items-center justify-between mb-2">
                        <span className="font-semibold text-gray-900">{template.name}</span>
                        {selected && <CheckCircleIcon className="h-5 w-5 text-primary" />}
                      </div>
                      <p className="text-sm text-gray-600">{template.description}</p>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="border-t border-gray-200 pt-6 space-y-4">
              <label className="flex items-center gap-3 text-sm font-medium text-gray-700">
                <input
                  type="checkbox"
                  checked={formData.addLogo}
                  onChange={(e) => setFormData((prev) => ({ ...prev, addLogo: e.target.checked }))}
                  className="h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
                />
                Add Leading company logo to the footer
              </label>
              <p className="text-xs text-gray-500">
                The Europass brandmark is always included at the top of the CV.
              </p>
            </div>
          </div>
        );

      default:
        return null;
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">CV Generator</h1>
        <p className="text-gray-600">Fill in details and generate a professional CV.</p>
      </div>

      <div className="bg-white rounded-lg shadow-sm border border-gray-200">
        <div className="p-6">
          <form ref={formRef} onSubmit={handleSubmit} onKeyDown={handleFormKeyDown}>
            {error && (
              <div className="mb-6 p-4 bg-red-50 border border-red-200 rounded-lg">
                <div className="flex items-start gap-3">
                  <ExclamationTriangleIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-red-600" />
                  <div>
                    <h3 className="font-semibold text-red-800 mb-1">Error</h3>
                    <p className="text-sm text-red-600">{error}</p>
                  </div>
                </div>
              </div>
            )}

            {queuedMessage && (
              <div className="mb-6 p-4 bg-green-50 border border-green-200 rounded-lg">
                <div className="flex items-start gap-3">
                  <CheckCircleIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-green-600" />
                  <p className="text-sm text-green-700">{queuedMessage}</p>
                </div>
              </div>
            )}

            <div className="mb-6 p-4 bg-primary/5 border border-primary/20 rounded-lg">
              <div className="flex items-start gap-3">
                <LightBulbIcon className="mt-0.5 h-5 w-5 flex-shrink-0 text-primary" />
                <div>
                  <h3 className="font-semibold text-gray-900 mb-2">Quick tips</h3>
                  <ul className="text-sm text-gray-700 space-y-1">
                    <li className="flex items-start gap-2"><span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" /><span>Press <strong>Enter</strong> to move to the next field.</span></li>
                    <li className="flex items-start gap-2"><span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" /><span>Use the section tabs to jump between parts of the CV.</span></li>
                    <li className="flex items-start gap-2"><span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" /><span>Pick a CV layout in the <strong>Style</strong> tab before adding it to the queue.</span></li>
                    <li className="flex items-start gap-2"><span className="mt-2 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary" /><span>The generated CV is added to the queue so you can continue working.</span></li>
                  </ul>
                </div>
              </div>
            </div>

            <div className="mb-6 border-b border-gray-200">
              <div className="flex overflow-x-auto gap-2 pb-3">
                {sections.map((section) => (
                  <button
                    key={section.id}
                    type="button"
                    onClick={() => setActiveSection(section.id)}
                    className={`flex items-center gap-2 px-4 py-2 rounded-lg whitespace-nowrap transition-all duration-200 text-sm font-medium ${
                      activeSection === section.id
                        ? "bg-primary text-white"
                        : "text-gray-600 hover:bg-gray-100"
                    }`}
                  >
                    {section.icon}
                    <span>{section.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="mb-8">
              <h2 className="text-xl font-semibold text-gray-900 mb-1">
                {sections.find((s) => s.id === activeSection)?.label}
              </h2>
              <p className="text-sm text-gray-600">
                Fill in the details below. <span className="text-red-600 font-medium">*</span> marks a required field. All others are optional.
              </p>
            </div>

            {renderSection()}

            <div className="flex justify-between mt-10 pt-6 border-t border-gray-200">
              <button
                type="button"
                onClick={goPrevSection}
                disabled={currentIndex === 0}
                className="px-5 py-2.5 border border-gray-300 text-gray-700 rounded-lg hover:border-gray-400 transition-all duration-200 font-medium disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <span className="flex items-center gap-2">
                  <ArrowLeftIcon className="h-4 w-4" />
                  Previous
                </span>
              </button>

              <div className="flex gap-3">
                {!isLastSection ? (
                  <button
                    type="button"
                    onClick={goNextSection}
                    className="px-6 py-2.5 bg-primary text-white rounded-lg hover:bg-primary/90 transition-all duration-200 font-medium"
                  >
                    <span className="flex items-center gap-2">
                      Next
                      <ArrowRightIcon className="h-4 w-4" />
                    </span>
                  </button>
                ) : (
                  <button
                    type="submit"
                    className="px-8 py-2.5 bg-primary text-white rounded-lg hover:bg-primary/90 transition-all duration-200 font-medium"
                  >
                    Add to queue
                  </button>
                )}
              </div>
            </div>
          </form>
        </div>
      </div>

      {showModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-3xl p-8 max-w-md w-full mx-auto transform animate-scale-in">
            <div className="text-center mb-6">
              <div className="w-16 h-16 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-4">
                <CheckCircleIcon className="h-8 w-8 text-green-600" />
              </div>
              <h3 className="text-2xl font-bold text-gray-800 mb-2">CV Generated</h3>
              <p className="text-gray-600">Your CV has been generated and saved.</p>
            </div>

            <p className="mb-5 text-xs text-gray-500 truncate" title={outputPath}>
              Saved to: {outputPath}
            </p>

            <div className="flex gap-4">
              <button
                onClick={() => setShowModal(false)}
                className="flex-1 py-3 border border-gray-300 text-gray-700 rounded-xl hover:border-gray-400 transition-all duration-200 font-medium"
              >
                Close
              </button>
              <button
                onClick={() => invoke("open_path", { path: outputPath })}
                className="flex-1 py-3 bg-primary text-white rounded-xl hover:bg-primary/90 transition-all duration-200 font-medium"
              >
                Open CV
              </button>
            </div>
          </div>
        </div>
      )}

      {showPostSubmitModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-3xl p-8 max-w-md w-full mx-auto transform animate-scale-in">
            <div className="text-center mb-6">
              <div className="w-16 h-16 bg-primary/10 rounded-full flex items-center justify-center mx-auto mb-4">
                <DocumentTextIcon className="h-8 w-8 text-primary" />
              </div>
              <h3 className="text-2xl font-bold text-gray-800 mb-2">CV added to queue</h3>
              <p className="text-gray-600">Do you want to keep editing this CV, or start a new one?</p>
            </div>

            <div className="flex gap-4">
              <button
                onClick={() => setShowPostSubmitModal(false)}
                className="flex-1 py-3 border border-gray-300 text-gray-700 rounded-xl hover:border-gray-400 transition-all duration-200 font-medium"
              >
                Continue editing
              </button>
              <button
                onClick={() => {
                  setFormData((prev) =>
                    createInitialFormData({ preserveStyle: true, from: prev })
                  );
                  setAddImage(false);
                  setActiveSection("basic");
                  setError("");
                  setShowPostSubmitModal(false);
                }}
                className="flex-1 py-3 bg-primary text-white rounded-xl hover:bg-primary/90 transition-all duration-200 font-medium"
              >
                Start new
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default CVGen;
