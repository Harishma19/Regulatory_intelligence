import { useEffect, useState } from "react";

function App() {
  const [findings, setFindings] = useState([]);

  useEffect(() => {
    fetch("http://127.0.0.1:8000/findings")
      .then((res) => res.json())
      .then((data) => setFindings(data))
      .catch((err) => console.log(err));
  }, []);

  return (
    <div>
      <h1>Regulatory Intelligence Dashboard</h1>
      <div syle={{ overflowX: "auto" }}>
        <table border="1">
          <thead>
            <tr>
              <th>S.No</th>
              <th>Crawl ID</th>
              <th>Timestamp</th>
              <th>Keyword</th>
              <th>Status</th>
              <th>Source</th>
              <th>Tag</th>
              <th>Table No</th>
              <th>Row No</th>
              <th>Source URL</th>
              <th>URL</th>
              <th>Parent URL</th>
              <th>Description</th>
            </tr>
          </thead>

          <tbody>
            {findings.map((item, index) => (
              <tr key={item._id}>
                <td>{index + 1}</td>
                <td>{item.crawl_id}</td>
                <td>{item.timestamp}</td>
                <td>{item.keyword}</td>
                <td
                  style={{
                    fontWeight: "bold",
                    color:
                      item.status === "modified"
                        ? "red"
                        : item.status === "new"
                          ? "green"
                          : "blue",
                  }}
                >
                  {item.status}
                </td>
                <td>{item.source}</td>
                <td>{item.tag}</td>
                <td>{item.table_no}</td>
                <td>{item.row_no}</td>
                <td>
                  <a href={item.source_url} target="_blank" rel="noreferrer">
                    {item.source_url}
                  </a>
                </td>
                <td>
                  <a href={item.searched_url} target="_blank" rel="noreferrer">
                    {item.searched_url}
                  </a>
                </td>
                <td>
                  <a href={item.parent_url} target="_blank" rel="noreferrer">
                    {item.parent_url}
                  </a>
                </td>

                <td title={item.description}>
                  {item.description?.slice(0, 100)}
                  {item.description?.length > 100 ? "..." : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default App;
