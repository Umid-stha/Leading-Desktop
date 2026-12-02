import { DocumentTextIcon, PencilSquareIcon } from "@heroicons/react/24/outline";
import { NavLink } from "react-router-dom";
import logo from "../assets/logoLMP.jpg";

const navigation = [
  { name: "Generate CV", href: "/cv-gen", icon: DocumentTextIcon },
  { name: "MOL Signer", href: "/offerletter", icon: PencilSquareIcon },
];

const Sidebar = () => {
  return (
    <div className="w-64 bg-white shadow-lg flex flex-col">
      <div className="p-6 border-b border-gray-200">
        <div className="flex items-center space-x-3">
          <img
            src={logo}
            alt="LMP Recruitment"
            className="h-11 w-11 rounded-lg object-contain"
          />
          <div>
            <h1 className="text-xl font-bold text-gray-900">LMP Recruitment</h1>
            <p className="text-sm text-gray-500">Desktop Tools</p>
          </div>
        </div>
      </div>

      <nav className="flex-1 px-4 py-6 space-y-2">
        {navigation.map((item) => (
          <NavLink
            key={item.name}
            to={item.href}
            className={({ isActive }) =>
              `flex items-center px-4 py-3 text-sm font-medium rounded-lg transition-colors duration-200 ${
                isActive
                  ? "bg-primary text-white"
                  : "text-gray-700 hover:bg-primary-light hover:text-primary"
              }`
            }
          >
            <item.icon className="w-5 h-5 mr-3" />
            {item.name}
          </NavLink>
        ))}
      </nav>

      <div className="p-4 border-t border-gray-200 text-xs text-gray-500">
        Local desktop app — no server required.
      </div>
    </div>
  );
};

export default Sidebar;
