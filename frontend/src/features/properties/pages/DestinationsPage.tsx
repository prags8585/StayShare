import { Link } from "react-router-dom";

const DESTINATIONS = [
  {
    name: "San Jose",
    subtitle: "Explore Silicon Valley",
    image: "https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?auto=format&fit=crop&w=1200&q=85",
  },
  {
    name: "San Francisco",
    subtitle: "Bay views and city lights",
    image: "https://images.unsplash.com/photo-1501594907352-04cda38ebc29?auto=format&fit=crop&w=1200&q=85",
  },
  {
    name: "Oakland",
    subtitle: "Culture, food and art",
    image: "https://images.unsplash.com/photo-1518391846015-55a9cc003b25?auto=format&fit=crop&w=1200&q=85",
  },
  {
    name: "Santa Cruz",
    subtitle: "Relax by the coast",
    image: "https://images.unsplash.com/photo-1500534623283-312aade485b7?auto=format&fit=crop&w=1200&q=85",
  },
  {
    name: "Los Angeles",
    subtitle: "Stay near the action",
    image: "https://images.unsplash.com/photo-1534190760961-74e8c1c5c3da?auto=format&fit=crop&w=1200&q=85",
  },
  {
    name: "San Diego",
    subtitle: "Sun, beaches and stays",
    image: "https://images.unsplash.com/photo-1535284768742-8f9d5b3d3e6c?auto=format&fit=crop&w=1200&q=85",
  },
];

export default function DestinationsPage() {
  return (
    <div className="destination-page">
      <div className="destination-content">
        <div className="destination-intro">
          <p className="destination-eyebrow">Welcome to StayShare</p>

          <h1>Where would you like to stay?</h1>

          <p>
            Discover comfortable stays in some of California’s most vibrant
            cities.
          </p>
        </div>

        <div className="destination-grid">
          {DESTINATIONS.map((destination) => (
            <Link
              key={destination.name}
              to={`/search?city=${encodeURIComponent(destination.name)}`}
              className="destination-card"
            >
              <img
                src={destination.image}
                alt={destination.name}
                className="destination-card-image"
              />

              <div className="destination-card-overlay" />

              <div className="destination-card-content">
                <h2>{destination.name}</h2>
                <p>{destination.subtitle}</p>
              </div>

              <span className="destination-card-arrow">↗</span>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}