const target = db.getSiblingDB("stayshare");
if (!target.getUser("stayshare")) {
  target.createUser({user: "stayshare", pwd: process.env.MONGO_APP_PASSWORD,
    roles: [{role: "readWrite", db: "stayshare"}]});
}
