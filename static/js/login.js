"use strict";
const statusBox = document.getElementById("status");
function showMessage(message) { statusBox.textContent = message; }
function showForgot() {
    document.getElementById("loginBox").classList.add("hidden");
    document.getElementById("forgotBox").classList.remove("hidden");
    showMessage("");
}
function showLogin() {
    document.getElementById("forgotBox").classList.add("hidden");
    document.getElementById("loginBox").classList.remove("hidden");
    document.getElementById("resetBox").classList.add("hidden");
    showMessage("");
}
async function postData(url, data = {}) {
    const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data)
    });
    return await response.json();
}
async function login() {
    const pin = document.getElementById("loginPin").value;
    if (!/^[0-9]{6}$/.test(pin)) { showMessage("Enter a valid 6-digit PIN."); return; }
    try {
        const result = await postData("/auth/login", {pin});
        if (result.success) { window.location.href = "/"; return; }
        showMessage(result.message || "Incorrect PIN.");
    } catch (error) { showMessage("Connection problem. Please try again."); }
}
async function sendOtp() {
    try {
        const result = await postData("/auth/forgot");
        showMessage(result.message || "Request processed.");
    } catch (error) { showMessage("Could not send OTP. Please try again."); }
}
async function verifyOtp() {
    const otp = document.getElementById("otp").value;
    if (!/^[0-9]{6}$/.test(otp)) { showMessage("Enter the 6-digit OTP."); return; }
    try {
        const result = await postData("/auth/verify-otp", {otp});
        if (result.success) {
            document.getElementById("resetBox").classList.remove("hidden");
            showMessage("OTP verified. Enter your new PIN.");
        } else { showMessage(result.message || "Invalid or expired OTP."); }
    } catch (error) { showMessage("Verification failed. Try again."); }
}
async function resetPin() {
    const pin = document.getElementById("newPin").value;
    const confirm = document.getElementById("confirmPin").value;
    if (!/^[0-9]{6}$/.test(pin)) { showMessage("New PIN must contain exactly 6 digits."); return; }
    if (pin !== confirm) { showMessage("PINs do not match."); return; }
    try {
        const result = await postData("/auth/reset-pin", {pin});
        if (result.success) {
            document.getElementById("loginPin").value = "";
            document.getElementById("newPin").value = "";
            document.getElementById("confirmPin").value = "";
            showLogin();
            showMessage("PIN updated successfully. Please log in.");
        } else { showMessage(result.message || "PIN reset failed."); }
    } catch (error) { showMessage("Could not reset PIN. Try again."); }
}
document.getElementById("loginPin").addEventListener("keydown", function(event) {
    if (event.key === "Enter") login();
});
document.querySelector('[data-action="login"]').addEventListener("click", login);
document.querySelector('[data-action="forgot"]').addEventListener("click", showForgot);
document.querySelector('[data-action="send-otp"]').addEventListener("click", sendOtp);
document.querySelector('[data-action="verify-otp"]').addEventListener("click", verifyOtp);
document.querySelector('[data-action="reset-pin"]').addEventListener("click", resetPin);
document.querySelector('[data-action="show-login"]').addEventListener("click", showLogin);