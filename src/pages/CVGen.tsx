import { useEffect, useState, type ChangeEvent, type FormEvent } from "react";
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
  PlusIcon,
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

const createInitialFormData = () => ({
  name: "",
  profession: "",
  dob: "",
  fatherName: "",
  birthPlace: "",
  motherName: "",
  nationality: "",
  gender: "",
  maritalStatus: "",
  languages: "",
  education: "",
  education_institute: "",
  education_country: "",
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

const CVGen = () => {
  const [addImage, setAddImage] = useState(false);

  const [formData, setFormData] = useState(createInitialFormData);

  const [showModal, setShowModal] = useState(false);
  const [outputPath, setOutputPath] = useState("");
  const [activeSection, setActiveSection] = useState("basic");
  const [error, setError] = useState("");
  const [queuedMessage, setQueuedMessage] = useState("");
  const [submittedJobId, setSubmittedJobId] = useState<string | null>(null);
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

  /** ------------------------
   * HANDLERS
   ---------------------------*/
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

  /** ------------------------
   * SUBMIT FORM
   ---------------------------*/
  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setQueuedMessage("");

    try {
      const output = await chooseSavePath("cv.pdf");
      if (!output) return;

      const payload: Record<string, unknown> = { output };
      Object.entries(formData).forEach(([key, value]) => {
        if (key === "experiences" || key === "skills") {
          payload[key] = value;
        } else if (key === "image") {
          payload.image = value ? (value as PickedFile).path : null;
        } else {
          payload[key] = value;
        }
      });

      const title = `CV · ${formData.name.trim() || "Untitled"}`;
      const jobId = enqueueJob({
        kind: "cv",
        title,
        command: "cv",
        payload,
      });

      setSubmittedJobId(jobId);
      setQueuedMessage(`${title} was added to the queue. You can start another CV.`);
      setFormData(createInitialFormData());
      setAddImage(false);
      setActiveSection("basic");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  /** ------------------------
   * SECTIONS
   ---------------------------*/
  const sections = [
    { id: "basic", label: "Basic Info", icon: <UserIcon className="h-4 w-4" /> },
    { id: "education", label: "Education", icon: <AcademicCapIcon className="h-4 w-4" /> },
    { id: "experience", label: "Experience", icon: <BriefcaseIcon className="h-4 w-4" /> },
    { id: "skills", label: "Skills", icon: <BoltIcon className="h-4 w-4" /> },
    { id: "physical", label: "Physical", icon: <HeartIcon className="h-4 w-4" /> },
    { id: "documents", label: "Documents", icon: <DocumentTextIcon className="h-4 w-4" /> },
  ];

  const renderSection = () => {
    switch (activeSection) {
      case "basic":
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Full Name *
                </label>
                <input
                  type="text"
                  name="name"
                  value={formData.name}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Enter your full name"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Desired Profession *
                </label>
                <input
                  type="text"
                  name="profession"
                  value={formData.profession}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Desired Profession"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Date of Birth *
                </label>
                <input
                  type="date"
                  name="dob"
                  value={formData.dob}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Gender *
                </label>
                <select
                  name="gender"
                  value={formData.gender}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  required
                >
                  <option value="">Select Gender</option>
                  <option value="Male">Male</option>
                  <option value="Female">Female</option>
                  <option value="Other">Other</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Father's Name
                </label>
                <input
                  type="text"
                  name="fatherName"
                  value={formData.fatherName}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Father's full name"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Mother's Name
                </label>
                <input
                  type="text"
                  name="motherName"
                  value={formData.motherName}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Mother's full name"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Birth Place
                </label>
                <input
                  type="text"
                  name="birthPlace"
                  value={formData.birthPlace}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Place of birth"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Nationality
                </label>
                <input
                  type="text"
                  name="nationality"
                  value={formData.nationality}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Nationality"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Marital Status
                </label>
                <select
                  name="maritalStatus"
                  value={formData.maritalStatus}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                >
                  <option value="">Select Status</option>
                  <option value="Single">Single</option>
                  <option value="Married">Married</option>
                  <option value="Divorced">Divorced</option>
                  <option value="Widowed">Widowed</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Languages
                </label>
                <input
                  type="text"
                  name="languages"
                  value={formData.languages}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="English, Hindi, etc."
                />
              </div>
            </div>
          </div>
        );

      case "education":
        return (
          <div className="space-y-6">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                Education Degree *
              </label>
              <input
                type="text"
                name="education"
                value={formData.education}
                onChange={handleChange}
                className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                placeholder="Describe educational background, degrees, certifications, etc."
                required
              />
            </div>
            
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Institute/University Name
                </label>
                <input
                  type="text"
                  name="education_institute"
                  value={formData.education_institute}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Name of institution"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Education Country
                </label>
                <input
                  type="text"
                  name="education_country"
                  value={formData.education_country}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Country where you studied"
                />
              </div>
            </div>
          </div>
        );

      case "experience":
        return (
          <div className="space-y-6">
            {formData.experiences.map((exp, expIndex) => (
              <div key={expIndex} className="border border-gray-200 rounded-2xl p-6 bg-gray-50">
                <div className="flex justify-between items-center mb-4">
                  <h3 className="text-lg font-semibold text-gray-800">Experience #{expIndex + 1}</h3>
                  {formData.experiences.length > 1 && (
                    <button
                      type="button"
                      onClick={() => removeExperience(expIndex)}
                      className="text-red-600 hover:text-red-700 text-sm font-medium"
                    >
                      Remove
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      Company *
                    </label>
                    <input
                      type="text"
                      placeholder="Company name"
                      value={exp.company}
                      onChange={(e) =>
                        handleExperienceChange(expIndex, "company", e.target.value)
                      }
                      className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                      required
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      Role *
                    </label>
                    <input
                      type="text"
                      placeholder="Position"
                      value={exp.role}
                      onChange={(e) =>
                        handleExperienceChange(expIndex, "role", e.target.value)
                      }
                      className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                      required
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      From Date *
                    </label>
                    <input
                      type="date"
                      value={exp.from}
                      onChange={(e) =>
                        handleExperienceChange(expIndex, "from", e.target.value)
                      }
                      className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      To Date *
                    </label>
                    <input
                      type="date"
                      value={exp.to}
                      onChange={(e) =>
                        handleExperienceChange(expIndex, "to", e.target.value)
                      }
                      className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                    />
                  </div>
                </div>

                <div className="mt-4">
                  <label className="block text-sm font-medium text-gray-700 mb-2">
                    Responsibilities
                  </label>
                  <textarea
                    name="responsibilities"
                    value={exp.responsibilities}
                    onChange={(e) => 
                      handleExperienceChange(expIndex, "responsibilities", e.target.value)
                    }
                    rows={6}
                    className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                    placeholder="Write the roles and responsiblities of the job. Seperate each point with '. ' *fullstop + space* ' for the listing."
                  />
                </div>
              </div>
            ))}

            <button
              type="button"
              onClick={addExperience}
              className="w-full py-4 border-2 border-dashed border-gray-300 rounded-2xl text-gray-600 hover:border-blue-500 hover:text-blue-500 transition-all duration-200 flex items-center justify-center gap-2"
            >
              <PlusIcon className="h-5 w-5" />
              Add Another Experience
            </button>
          </div>
        );

      case "skills":
        return (
          <div className="space-y-6">
            {formData.skills.map((skill, idx) => (
              <div key={idx} className="flex gap-2">
                <input
                  type="text"
                  placeholder="Enter a skill"
                  value={skill}
                  onChange={(e) => handleSkillChange(idx, e.target.value)}
                  className="flex-1 px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                />
                <button
                  type="button"
                  onClick={() => removeSkill(idx)}
                  className="px-4 py-3 bg-red-500 text-white rounded-xl hover:bg-red-600 transition-colors duration-200"
                >
                  Remove
                </button>
              </div>
            ))}

            <button
              type="button"
              onClick={addSkill}
              className="w-full py-4 border-2 border-dashed border-gray-300 rounded-2xl text-gray-600 hover:border-blue-500 hover:text-blue-500 transition-all duration-200 flex items-center justify-center gap-2"
            >
              <PlusIcon className="h-5 w-5" />
              Add Another Skill
            </button>
          </div>
        );

      case "physical":
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Height
                </label>
                <input
                  type="text"
                  name="height"
                  value={formData.height}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="e.g., 5'8'' or 172 cm"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Weight
                </label>
                <input
                  type="text"
                  name="weight"
                  value={formData.weight}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="e.g., 68 kg"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Blood Group
                </label>
                <select
                  name="bloodGroup"
                  value={formData.bloodGroup}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                >
                  <option value="">Select Blood Group</option>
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
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Medical History
                </label>
                <input
                  type="text"
                  name="medicalHistory"
                  value={formData.medicalHistory}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Any medical conditions"
                />
              </div>
            </div>
          </div>
        );

      case "documents":
        return (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Passport Number
                </label>
                <input
                  type="text"
                  name="passportNumber"
                  value={formData.passportNumber}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Passport number"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Issue Address
                </label>
                <input
                  type="text"
                  name="issueAddress"
                  value={formData.issueAddress}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                  placeholder="Where it was issued"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Issue Date
                </label>
                <input
                  type="date"
                  name="issueDate"
                  value={formData.issueDate}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Expiry Date
                </label>
                <input
                  type="date"
                  name="expiryDate"
                  value={formData.expiryDate}
                  onChange={handleChange}
                  className="w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
                />
              </div>
            </div>
            
            <div className="flex flex-row items-center gap-2">
              <div className="block text-sm font-medium text-gray-700">
                Add Image 
              </div>
              <input
                type="checkbox"
                checked={addImage}
                onChange={(e) => {
                  setAddImage(e.target.checked)
                  if(!e.target.checked){
                    setFormData({...formData, image: null})
                  }
                }}
                className="px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
              />
            </div>

            {addImage && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Photo
                </label>
                <div
                  className="border-2 border-dashed border-gray-300 rounded-2xl p-8 text-center hover:border-blue-500 transition-all duration-200"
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
                  <input
                    type="file"
                    accept="image/*"
                    onChange={handleImageUpload}
                    className="hidden"
                    id="image-upload"
                  />
                  <button
                    type="button"
                    onClick={handleImagePick}
                    className="cursor-pointer block w-full"
                  >
                    <CameraIcon className="mx-auto mb-2 h-10 w-10 text-gray-400" />
                    <p className="text-gray-600 mb-2">
                      {formData.image ? formData.image.name : "Click to upload profile photo"}
                    </p>
                    <p className="text-sm text-gray-500">
                      Recommended: Square image, max 2MB
                    </p>
                  </button>
                </div>
              </div>
            )}
            
            <div className="flex flex-row items-center gap-2">
              <div className="block text-sm font-medium text-gray-700">
                Add Company Logo 
              </div>
              <input
                type="checkbox"
                checked={formData.addLogo}
                onChange={(e) => setFormData((prev) => ({...prev, addLogo: e.target.checked}))}
                className="px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-transparent transition-all duration-200"
              />
            </div>
          </div>
        );

      default:
        return null;
    }
  };

  /** ------------------------
   * RENDER
   ---------------------------*/
  return (
    <div className="min-h-screen bg-gradient-to-br from-blue-50 to-indigo-100 py-8">
      <div className="max-w-6xl mx-auto px-4">
        {/* Header */}
        <div className="text-center mb-8">
          <h1 className="text-4xl font-bold text-gray-800 mb-3">
            CV Generator
          </h1>
          <p className="text-lg text-gray-600 max-w-2xl mx-auto">
            Fill in details and generate a professional resume instantly.
          </p>
        </div>

        <div className="bg-white rounded-3xl shadow-xl overflow-hidden">
          {/* Progress Navigation */}
          <div className="border-b border-gray-200">
            <div className="flex overflow-x-auto py-4 px-6 space-x-2">
              {sections.map((section) => (
                <button
                  key={section.id}
                  onClick={() => setActiveSection(section.id)}
                  className={`flex items-center gap-2 px-4 py-2 rounded-full whitespace-nowrap transition-all duration-200 ${
                    activeSection === section.id
                      ? "bg-blue-500 text-white shadow-md"
                      : "text-gray-600 hover:bg-gray-100"
                  }`}
                >
                  {section.icon}
                  <span className="font-medium">{section.label}</span>
                </button>
              ))}
            </div>
          </div>

          {/* Form Content */}
          <div className="p-8">
            <form onSubmit={handleSubmit}>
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

              <div className="mb-8">
                <h2 className="text-2xl font-bold text-gray-800 mb-2">
                  {sections.find(s => s.id === activeSection)?.label}
                </h2>
                <p className="text-gray-600">
                  Please provide {sections.find(s => s.id === activeSection)?.label.toLowerCase()}
                </p>
              </div>

              {renderSection()}

              {/* Navigation Buttons */}
              <div className="flex justify-between mt-12 pt-6 border-t border-gray-200">
                <button
                  type="button"
                  onClick={() => {
                    const currentIndex = sections.findIndex(s => s.id === activeSection);
                    if (currentIndex > 0) {
                      setActiveSection(sections[currentIndex - 1].id);
                    }
                  }}
                  className="px-6 py-3 border border-gray-300 text-gray-700 rounded-xl hover:border-blue-500 hover:text-blue-500 transition-all duration-200 font-medium"
                >
                  <span className="flex items-center gap-2">
                    <ArrowLeftIcon className="h-4 w-4" />
                    Previous
                  </span>
                </button>

                <div className="flex gap-4">
                  {activeSection === sections[sections.length - 1].id ? (
                    <button
                      type="submit"
                      className="px-8 py-3 bg-green-500 text-white rounded-xl hover:bg-green-600 transition-all duration-200 font-medium"
                    >
                      Add to queue
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.preventDefault()
                        const currentIndex = sections.findIndex(s => s.id === activeSection);
                        if (currentIndex < sections.length - 1) {
                          setActiveSection(sections[currentIndex + 1].id);
                        }
                      }}
                      className="px-8 py-3 bg-blue-500 text-white rounded-xl hover:bg-blue-600 transition-all duration-200 font-medium"
                    >
                      <span className="flex items-center gap-2">
                        Next
                        <ArrowRightIcon className="h-4 w-4" />
                      </span>
                    </button>
                  )}
                </div>
              </div>
            </form>
          </div>
        </div>
      </div>

      {/* Success Modal */}
      {showModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-3xl p-8 max-w-md w-full mx-auto transform animate-scale-in">
            <div className="text-center mb-6">
              <div className="w-16 h-16 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-4">
                <CheckCircleIcon className="h-8 w-8 text-green-600" />
              </div>
              <h3 className="text-2xl font-bold text-gray-800 mb-2">
                Success!
              </h3>
              <p className="text-gray-600">
                Your CV has been generated successfully. Ready to download?
              </p>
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
                className="flex-1 py-3 bg-blue-500 text-white rounded-xl hover:bg-blue-600 transition-all duration-200 font-medium"
              >
                Open CV
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default CVGen;