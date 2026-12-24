const search = document.getElementById("instant-search");
if (search) {
  search.addEventListener("input", () => {
    const value = search.value.toLowerCase();
    document.querySelectorAll("[data-search]").forEach(card => {
      card.hidden = !card.dataset.search.includes(value);
    });
  });
}

document.querySelectorAll(".kanban-card").forEach(card => {
  card.addEventListener("dragstart", () => card.classList.add("dragging"));
  card.addEventListener("dragend", () => card.classList.remove("dragging"));
});

document.querySelectorAll(".kanban-column").forEach(column => {
  column.addEventListener("dragover", event => {
    event.preventDefault();
    column.classList.add("dragover");
  });
  column.addEventListener("dragleave", () => column.classList.remove("dragover"));
  column.addEventListener("drop", event => {
    event.preventDefault();
    column.classList.remove("dragover");
    const card = document.querySelector(".dragging");
    if (!card) return;
    const form = new FormData();
    form.append("status", column.dataset.status);
    fetch(`/kanban/${card.dataset.id}/move`, {method:"POST", body:form})
      .then(() => location.reload());
  });
});

const timerDisplay = document.getElementById("timer");
if (timerDisplay) {
  let seconds = 25 * 60;
  let interval = null;
  let selectedMinutes = 25;
  const render = () => {
    timerDisplay.textContent =
      `${String(Math.floor(seconds / 60)).padStart(2,"0")}:${String(seconds % 60).padStart(2,"0")}`;
  };
  document.querySelectorAll(".timer-tabs button").forEach(button => {
    button.addEventListener("click", () => {
      document.querySelector(".timer-tabs .active").classList.remove("active");
      button.classList.add("active");
      selectedMinutes = Number(button.dataset.minutes);
      seconds = selectedMinutes * 60;
      render();
    });
    const customMinutes = document.getElementById("custom-minutes");
    customMinutes.addEventListener("change", () => {
      selectedMinutes = Math.max(1, Number(customMinutes.value) || 25);
      seconds = selectedMinutes * 60;
      render();
    });
  });
  document.getElementById("start-timer").addEventListener("click", () => {
    if (interval) return;
    interval = setInterval(() => {
      seconds--;
      render();
      if (seconds <= 0) {
        clearInterval(interval);
        interval = null;
        const audio = new AudioContext();
        const oscillator = audio.createOscillator();
        oscillator.connect(audio.destination);
        oscillator.start();
        oscillator.stop(audio.currentTime + .35);
        document.getElementById("focus-minutes").value = selectedMinutes;
        document.getElementById("focus-task-id").value =
          document.getElementById("focus-task").value;
        document.getElementById("focus-form").submit();
      }
    }, 1000);
  });
  document.getElementById("pause-timer").addEventListener("click", () => {
    clearInterval(interval);
    interval = null;
  });
  document.getElementById("reset-timer").addEventListener("click", () => {
    clearInterval(interval);
    interval = null;
    seconds = selectedMinutes * 60;
    render();
  });
}
