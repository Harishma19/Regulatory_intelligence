import { GoogleLogin } from "@react-oauth/google";
import { jwtDecode } from "jwt-decode";

function Login({ setUser }) {
  function handleSuccess(response) {
    const user = jwtDecode(response.credential);

    console.log(user);

    localStorage.setItem("user", JSON.stringify(user));
    setUser(user);
  }

  return (
    <div
      style={{
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        height: "100vh",
        flexDirection: "column",
        gap: 20,
      }}
    >
      <h1>Regulatory Intelligence</h1>

      <GoogleLogin
        onSuccess={handleSuccess}
        onError={() => console.log("Login failed")}
      />
    </div>
  );
}

export default Login;
