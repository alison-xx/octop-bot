import { lazy, Suspense, useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import BrandLoading from "../../components/BrandLoading";
import { botCloudComputerApi } from "../../api/modules/botCloudComputer";

const InvitePage = lazy(() => import("../Invite"));

/**
 * Bot web build invite links, outside the Bot client shell. Only a private enterprise
 * deployment signs people up with invites; anywhere else the link goes to sign-in.
 */
export default function BotInviteRoute() {
  const [enterprise, setEnterprise] = useState<boolean | null>(null);
  useEffect(() => {
    let mounted = true;
    botCloudComputerApi
      .serverInfo()
      .then((info) => info.capabilities.enterprise_license === true)
      .catch(() => false)
      .then((value) => mounted && setEnterprise(value));
    return () => {
      mounted = false;
    };
  }, []);

  if (enterprise === null) return <BrandLoading viewport />;
  if (!enterprise) return <Navigate replace to="/login" />;
  return (
    <Suspense fallback={<BrandLoading viewport />}>
      <InvitePage />
    </Suspense>
  );
}
